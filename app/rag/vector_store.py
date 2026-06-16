from __future__ import annotations

import asyncio
import json
import logging
import shutil
from functools import partial
from pathlib import Path
from typing import Union

import faiss
import numpy as np
from filelock import FileLock
from collections import OrderedDict
from app.core.config import get_settings
from app.rag.embeddings import EMBEDDING_DIM
from app.utils.supabase_storage import upload_file
import os
from app.utils.supabase_storage import download_file
logger = logging.getLogger(__name__)

VectorInput = Union[list[list[float]], np.ndarray]


class VectorStoreManager:

    def __init__(self, dim: int = EMBEDDING_DIM):
        self.dim = dim

        self._cache: OrderedDict[str, faiss.IndexIDMap2] = OrderedDict()
        self._metadata_cache: OrderedDict[str, dict[int, str]] = OrderedDict()

        self._locks: dict[str, asyncio.Lock] = {}
        self._base: Path | None = None

    # ------------------------------------------------------------------
    # Path Management
    # ------------------------------------------------------------------

    @property
    def base(self) -> Path:
        if self._base is None:
            self._base = get_settings().data_dir / "vector_store"
            self._base.mkdir(parents=True, exist_ok=True)
        return self._base

    def _lock(self, client_id: str):
        if client_id not in self._locks:
            self._locks[client_id] = asyncio.Lock()
        return self._locks[client_id]

    def _paths(self, client_id: str):
        namespace = self._namespace(client_id)

        # 🔥 Use /tmp for Render (ephemeral but safe during runtime)
        root = Path("/tmp/vector_store") / namespace
        root.mkdir(parents=True, exist_ok=True)

        return {
            "index": root / "index.faiss",
            "backup": root / "index.faiss.bak",
            "meta": root / "meta.json",
            "lock": root / "index.lock",
        }

    @staticmethod
    def _namespace(client_id: str) -> str:
        raw = str(client_id or "").strip()

        # 🔥 FIX: strip ALL client_ prefixes before adding exactly one
        while raw.startswith("client_"):
            raw = raw[len("client_"):]

        safe = "".join(ch for ch in raw if ch.isalnum() or ch in {"-", "_"})

        if not safe:
            raise ValueError("Invalid client_id namespace")

        return f"client_{safe}"

    # ------------------------------------------------------------------
    # Vector Conversion
    # ------------------------------------------------------------------

    @staticmethod
    def _to_float32(vectors: VectorInput) -> np.ndarray:
        arr = np.asarray(vectors, dtype="float32")

        if arr.ndim == 1:
            arr = arr.reshape(1, -1)

        if arr.ndim != 2:
            raise ValueError(f"Expected 2D vectors, got {arr.shape}")

        return np.ascontiguousarray(arr)

    # ------------------------------------------------------------------
    # Index Creation
    # ------------------------------------------------------------------

    def _create_index(self):
        inner = faiss.IndexFlatIP(self.dim)
        return faiss.IndexIDMap2(inner)

    # ------------------------------------------------------------------
    # Disk Load (Recovery Safe)
    # ------------------------------------------------------------------

    def _load_index_sync(self, paths):

        with FileLock(str(paths["lock"])):

            # Primary index load
            if paths["index"].exists():
                try:
                    return faiss.read_index(str(paths["index"]))
                except Exception as exc:
                    logger.error("Index corrupt: %s", exc)

                    # Backup recovery
                    if paths["backup"].exists():
                        try:
                            return faiss.read_index(str(paths["backup"]))
                        except Exception:
                            pass

            return self._create_index()

    # ------------------------------------------------------------------
    # Disk Save (UTF8 Safe + Atomic Write)
    # ------------------------------------------------------------------
    def _save_index_sync(self, paths, index, meta):

        with FileLock(str(paths["lock"])):

            # ----------------------------------------------------------
            # Backup previous index
            # ----------------------------------------------------------
            if paths["index"].exists():
                try:
                    shutil.copy(paths["index"], paths["backup"])
                except Exception:
                    logger.exception("faiss_backup_failed")

            # ----------------------------------------------------------
            # Save FAISS index locally
            # ----------------------------------------------------------
            faiss.write_index(index, str(paths["index"]))

            # ----------------------------------------------------------
            # Save metadata locally
            # ----------------------------------------------------------
            tmp = paths["meta"].with_suffix(".tmp")

            serializable_meta = {str(k): v for k, v in meta.items()}
            next_id = int(max(meta.keys(), default=-1) + 1)

            tmp.write_text(
                json.dumps(
                    {
                        "_next_id": next_id,
                        "map": serializable_meta,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            tmp.replace(paths["meta"])

            # ----------------------------------------------------------
            # VERIFY LOCAL FILES EXIST
            # ----------------------------------------------------------
            namespace = paths["index"].parent.name

            index_path = str(paths["index"])
            meta_path = str(paths["meta"])

            logger.warning(f"FAISS INDEX PATH: {index_path}")
            logger.warning(f"FAISS META PATH : {meta_path}")

            if not os.path.isfile(index_path):
                raise RuntimeError(
                    f"index.faiss was not created: {index_path}"
                )

            if not os.path.isfile(meta_path):
                raise RuntimeError(
                    f"meta.json was not created: {meta_path}"
                )

            logger.warning(
                f"INDEX SIZE = {os.path.getsize(index_path)} bytes"
            )

            logger.warning(
                f"META SIZE = {os.path.getsize(meta_path)} bytes"
            )

            # ----------------------------------------------------------
            # UPLOAD TO SUPABASE
            # ----------------------------------------------------------
            try:

                upload_index_path = (
                    f"vector_store/{namespace}/index.faiss"
                )

                upload_meta_path = (
                    f"vector_store/{namespace}/meta.json"
                )

                logger.warning(
                    f"UPLOAD INDEX => {upload_index_path}"

                )

                logger.warning(
                    f"UPLOAD META  => {upload_meta_path}"
                )

                with open(index_path, "rb") as f:

                    result = upload_file(
                        f,
                        upload_index_path,
                    )

                    logger.warning(
                        f"INDEX UPLOAD RESULT: {result}"
                    )

                with open(meta_path, "rb") as f:

                    result = upload_file(
                        f,
                        upload_meta_path,
                    )

                    logger.warning(
                        f"META UPLOAD RESULT: {result}"
                    )

                logger.info(
                    "faiss_upload_success",
                    extra={
                        "client_id": namespace,
                        "index_size": os.path.getsize(index_path),
                        "meta_size": os.path.getsize(meta_path),
                    },
                )

            except Exception as e:

                logger.exception(
                    "faiss_upload_failed",
                    extra={
                        "client_id": namespace,
                        "index_path": index_path,
                        "meta_path": meta_path,
                        "error": str(e),
                    },
                )

                raise
    # ------------------------------------------------------------------
    # Index Loader
    # ------------------------------------------------------------------

    async def _get_index(self, client_id: str):

        paths = self._paths(client_id)

        if client_id in self._cache:
            self._cache.move_to_end(client_id)
            self._metadata_cache.move_to_end(client_id)
            return self._cache[client_id], paths

        namespace = self._namespace(client_id)
        legacy_namespace = f"client_{namespace}"  # handles double-prefix legacy uploads

        remote_index = f"vector_store/{namespace}/index.faiss"
        remote_meta = f"vector_store/{namespace}/meta.json"
        legacy_remote_index = f"vector_store/{legacy_namespace}/index.faiss"
        legacy_remote_meta = f"vector_store/{legacy_namespace}/meta.json"

        # Download index if missing
        if not paths["index"].exists():
            try:
                download_file(remote_index, str(paths["index"]))
                logger.info("faiss_index_downloaded", extra={"client_id": client_id})
            except Exception as e1:
                # 🔥 FIX: try legacy double-prefix path (client_client_...)
                try:
                    download_file(legacy_remote_index, str(paths["index"]))
                    logger.info(
                        "faiss_index_downloaded_legacy_path",
                        extra={"client_id": client_id, "path": legacy_remote_index},
                    )
                except Exception as e2:
                    logger.error(
                        "faiss_index_download_failed",
                        extra={
                            "client_id": client_id,
                            "tried_primary": remote_index,
                            "tried_legacy": legacy_remote_index,
                            "error": str(e2),
                        }
                    )
                    raise

        # Download metadata if missing
        if not paths["meta"].exists():
            try:
                download_file(remote_meta, str(paths["meta"]))
                logger.info("faiss_meta_downloaded", extra={"client_id": client_id})
            except Exception as e1:
                # 🔥 FIX: try legacy double-prefix path
                try:
                    download_file(legacy_remote_meta, str(paths["meta"]))
                    logger.info(
                        "faiss_meta_downloaded_legacy_path",
                        extra={"client_id": client_id, "path": legacy_remote_meta},
                    )
                except Exception as e2:
                    logger.warning(
                        "faiss_meta_download_failed_using_empty",
                        extra={"client_id": client_id, "error": str(e2)},
                    )
                    # meta missing is recoverable — continue with empty meta

        loop = asyncio.get_running_loop()
        index = await loop.run_in_executor(
            None,
            partial(self._load_index_sync, paths),
        )

        meta: dict[int, str] = {}
        try:
            if paths["meta"].exists():
                raw = json.loads(paths["meta"].read_text(encoding="utf-8") or "{}")
                raw_map = raw.get("map", raw) if isinstance(raw, dict) else {}

                if isinstance(raw_map, dict):
                    for k, v in raw_map.items():
                        try:
                            idx = int(k)
                        except (TypeError, ValueError):
                            continue

                        if isinstance(v, dict):
                            value = v.get("id") or v.get("embedding_id")
                        else:
                            value = v

                        if value is None:
                            continue

                        eid = str(value).strip()
                        if eid:
                            meta[idx] = eid
        except Exception:
            logger.exception(
                "faiss_meta_load_failed_using_empty",
                extra={"client_id": client_id, "path": str(paths["meta"])},
            )
            meta = {}

        self._cache[client_id] = index
        self._metadata_cache[client_id] = meta
        self._cache.move_to_end(client_id)
        self._metadata_cache.move_to_end(client_id)
        return index, paths
    # ------------------------------------------------------------------
    # Add Vector
    # ------------------------------------------------------------------
    async def add(
            self,
            client_id: str,
            vectors,
            embedding_ids: list[str],
            metadatas: list[dict] | None = None,
    ):
        prepared = self._to_float32(vectors)

        if len(prepared) != len(embedding_ids):
            raise ValueError("vector/embedding_id length mismatch")

        # metadata no longer needed for FAISS mapping (kept for compatibility)
        if metadatas and len(metadatas) != len(embedding_ids):
            raise ValueError("metadata length mismatch")

        async with self._lock(client_id):

            index, paths = await self._get_index(client_id)

            # ✅ meta now stores ONLY embedding_id (string)
            meta: dict[int, str] = self._metadata_cache.get(client_id, {})

            # ✅ FIX: existing ids are simple strings
            existing_ids = set(meta.values())

            filtered_vectors = []
            filtered_ids = []

            for vec, eid in zip(prepared, embedding_ids):
                if not eid:
                    continue

                eid = str(eid)

                if eid in existing_ids:
                    continue

                filtered_vectors.append(vec)
                filtered_ids.append(eid)

            if not filtered_vectors:
                return

            prepared = np.array(filtered_vectors, dtype="float32")

            # ✅ normalize for cosine similarity
            faiss.normalize_L2(prepared)

            start_id = int(max(meta.keys(), default=-1) + 1)

            ids = np.arange(
                start_id,
                start_id + len(prepared),
                dtype="int64",
            )

            index.add_with_ids(prepared, ids)

            # ✅ CRITICAL FIX: store ONLY embedding_id
            for i, eid in zip(ids.tolist(), filtered_ids):
                meta[int(i)] = eid

            self._metadata_cache[client_id] = meta

            loop = asyncio.get_running_loop()

            await loop.run_in_executor(
                None,
                partial(self._save_index_sync, paths, index, meta),
            )
    # ------------------------------------------------------------------
    # Search Path
    # ------------------------------------------------------------------
    async def search(
            self,
            client_id: str,
            query_vector,
            top_k: int = 5,
            allowed_ids: list[str] | None = None,
    ):
        logger.debug("FAISS search called", extra={"client_id": client_id})

        namespace = self._namespace(client_id)
        prepared = self._to_float32(query_vector)
        faiss.normalize_L2(prepared)

        index_result = await self._get_index(client_id)
        if index_result is None:
            logger.error("faiss_index_unavailable", extra={"client_id": client_id})
            return []
        index, _ = index_result

        if index.ntotal == 0:
            return []

        # ✅ normalize allowed_ids once
        allowed_set = set(map(str, allowed_ids)) if allowed_ids else None
        if allowed_ids is not None and not allowed_set:
            return []

        # 🔥 balanced internal_k
        if allowed_set:
            internal_k = min(index.ntotal, max(top_k * 3, top_k))
        else:
            internal_k = min(index.ntotal, top_k * 2)

        loop = asyncio.get_running_loop()

        scores, ids = await loop.run_in_executor(
            None,
            partial(index.search, prepared, internal_k),
        )

        meta: dict[int, str] = self._metadata_cache.get(client_id, {})
        if not meta:
            reloaded = await self._get_index(client_id)
            if reloaded is None:
                logger.error("faiss_meta_reload_failed", extra={"client_id": client_id})
                return []
            meta = self._metadata_cache.get(client_id, {})

        results = []
        seen = set()

        for score, idx in zip(scores[0], ids[0]):
            if idx == -1:
                continue

            # ✅ FIX: direct string mapping only
            embedding_id = meta.get(int(idx))

            # 🔥 STRICT VALIDATION (CRITICAL FIX)
            if not embedding_id or not isinstance(embedding_id, str):
                continue

            # ✅ filter by allowed ids
            if allowed_set and embedding_id not in allowed_set:
                continue

            if embedding_id in seen:
                continue

            normalized_score = float(np.clip((float(score) + 1.0) / 2.0, 0.0, 1.0))
            results.append((embedding_id, normalized_score))
            seen.add(embedding_id)

            # 🔥 early stop for performance
            if len(results) >= top_k:
                break

        if allowed_set:
            results = [item for item in results if item[0] in allowed_set]

        logger.debug(
            "faiss_search_result",
            extra={
                "client_id": client_id,
                "namespace": namespace,
                "allowed_ids_count": len(allowed_set) if allowed_set else 0,
                "result_count": len(results),
            },
        )
        return results
    # ------------------------------------------------------------------
    # Reset Client Store
    # ------------------------------------------------------------------
    async def delete_by_filter(self, client_id: str, filters: dict):

        import numpy as np

        if "document_id" not in filters:
            return

        doc_id = str(filters["document_id"])
        target_version = filters.get("document_version <")

        async with self._lock(client_id):

            index, paths = await self._get_index(client_id)
            meta = self._metadata_cache.get(client_id, {})

            logger.info(
                "vector_cleanup_start",
                extra={
                    "client_id": client_id,
                    "document_id": doc_id,
                    "target_version": target_version,
                    "total_vectors": index.ntotal,
                    "meta_count": len(meta),
                },
            )

            to_remove = []

            for idx, value in meta.items():

                try:

                    if isinstance(value, dict):
                        eid = str(
                            value.get("id")
                            or value.get("embedding_id")
                            or ""
                        )
                    else:
                        eid = str(value)

                    if not eid:
                        continue

                    # Expected format:
                    # document_id:chunk_hash:version
                    #
                    # Example:
                    # 24:c664d12408b87847...:1

                    parts = eid.split(":")

                    if len(parts) < 3:
                        continue

                    embedding_doc_id = parts[0]

                    try:
                        embedding_version = int(parts[-1])
                    except Exception:
                        continue

                    if embedding_doc_id != doc_id:
                        continue

                    # Version-aware cleanup
                    if target_version is not None:

                        if embedding_version >= int(target_version):
                            continue

                    to_remove.append(idx)

                except Exception as e:

                    logger.warning(
                        "vector_cleanup_skip_invalid_meta",
                        extra={
                            "idx": idx,
                            "value": str(value),
                            "error": str(e),
                        },
                    )

            if not to_remove:
                logger.info(
                    "vector_cleanup_no_match",
                    extra={
                        "client_id": client_id,
                        "document_id": doc_id,
                        "target_version": target_version,
                    },
                )

                return

            # Safety guard:
            # Never allow version cleanup to wipe entire index.
            if (
                    target_version is not None
                    and len(to_remove) == index.ntotal
            ):
                logger.error(
                    "vector_cleanup_aborted_full_delete",
                    extra={
                        "client_id": client_id,
                        "document_id": doc_id,
                        "target_version": target_version,
                        "vectors": index.ntotal,
                    },
                )
                return

            remove_ids = np.array(
                to_remove,
                dtype="int64",
            )

            try:

                index.remove_ids(remove_ids)

            except Exception:

                logger.exception(
                    "faiss_remove_failed"
                )

                raise

            for rid in to_remove:
                meta.pop(rid, None)

            loop = asyncio.get_running_loop()

            await loop.run_in_executor(
                None,
                partial(
                    self._save_index_sync,
                    paths,
                    index,
                    meta,
                ),
            )

            logger.info(
                "vector_cleanup_complete",
                extra={
                    "client_id": client_id,
                    "document_id": doc_id,
                    "target_version": target_version,
                    "removed_vectors": len(to_remove),
                    "remaining_vectors": index.ntotal,
                },
            )

    async def reset_client(self, client_id: str):

        async with self._lock(client_id):

            self._cache.pop(client_id, None)
            self._metadata_cache.pop(client_id, None)

            paths = self._paths(client_id)

            loop = asyncio.get_running_loop()

            await loop.run_in_executor(
                None,
                partial(self._reset_sync, paths),
            )

    @staticmethod
    def _reset_sync(paths):

        with FileLock(str(paths["lock"])):

            for key in ("index", "backup", "meta"):
                if paths[key].exists():
                    paths[key].unlink()


vector_store = VectorStoreManager()