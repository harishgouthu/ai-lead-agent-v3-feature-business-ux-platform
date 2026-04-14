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
        root = self.base / client_id
        root.mkdir(parents=True, exist_ok=True)

        return {
            "index": root / "index.faiss",
            "backup": root / "index.faiss.bak",
            "meta": root / "meta.json",
            "lock": root / "index.lock",
        }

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

            # Backup previous index
            if paths["index"].exists():
                try:
                    shutil.copy(paths["index"], paths["backup"])
                except Exception:
                    pass

            # Save FAISS index
            faiss.write_index(index, str(paths["index"]))

            # UTF-8 metadata atomic write
            tmp = paths["meta"].with_suffix(".tmp")

            tmp.write_text(
                json.dumps(meta, ensure_ascii=False),
                encoding="utf-8",
            )

            tmp.replace(paths["meta"])

    # ------------------------------------------------------------------
    # Index Loader
    # ------------------------------------------------------------------

    async def _get_index(self, client_id: str):

        paths = self._paths(client_id)

        # ✅ If already cached → mark as recently used
        if client_id in self._cache:
            self._cache.move_to_end(client_id)
            self._metadata_cache.move_to_end(client_id)
            return self._cache[client_id], paths

        loop = asyncio.get_running_loop()

        index = await loop.run_in_executor(
            None,
            partial(self._load_index_sync, paths),
        )

        meta: dict[int, str] = {}

        if paths["meta"].exists():
            try:
                raw = paths["meta"].read_text(encoding="utf-8")
                meta = {int(k): v for k, v in json.loads(raw).items()}
            except Exception:
                logger.warning(
                    "Metadata corrupted client_id=%s",
                    client_id
                )
                meta = {}

        # ✅ Consistency check between FAISS index and metadata
        if index.ntotal != len(meta):
            logger.warning(
                "FAISS index and metadata mismatch | client_id=%s | index=%d meta=%d",
                client_id,
                index.ntotal,
                len(meta),
            )

        # ✅ LRU eviction (remove least recently used)
        MAX_CLIENTS = 100
        if len(self._cache) >= MAX_CLIENTS:
            old_client, _ = self._cache.popitem(last=False)
            self._metadata_cache.pop(old_client, None)

        # ✅ Add as most recently used
        self._cache[client_id] = index
        self._metadata_cache[client_id] = meta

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

        if metadatas and len(metadatas) != len(embedding_ids):
            raise ValueError("metadata length mismatch")

        # fallback if metadata not provided
        if metadatas is None:
            metadatas = [{} for _ in embedding_ids]

        async with self._lock(client_id):

            index, paths = await self._get_index(client_id)

            # 🔥 CHANGE: meta now stores FULL metadata (not just id)
            meta = self._metadata_cache.get(client_id, {})

            # prevent duplicates
            existing_ids = {v.get("embedding_id") for v in meta.values()}

            filtered_vectors = []
            filtered_ids = []
            filtered_meta = []

            for vec, eid, md in zip(prepared, embedding_ids, metadatas):
                if eid in existing_ids:
                    continue
                filtered_vectors.append(vec)
                filtered_ids.append(eid)

                # ensure embedding_id always present
                md = md or {}
                md["embedding_id"] = eid
                filtered_meta.append(md)

            if not filtered_vectors:
                return

            prepared = np.array(filtered_vectors, dtype="float32")
            embedding_ids = filtered_ids
            metadatas = filtered_meta

            # normalize for cosine similarity
            faiss.normalize_L2(prepared)

            start_id = index.ntotal

            ids = np.arange(
                start_id,
                start_id + len(prepared),
                dtype="int64",
            )

            index.add_with_ids(prepared, ids)

            # 🔥 STORE FULL METADATA
            for i, md in zip(ids.tolist(), metadatas):
                meta[int(i)] = md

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

        prepared = self._to_float32(query_vector)

        # ❌ REMOVED: already normalized in embedding step
        # faiss.normalize_L2(prepared)

        index, _ = await self._get_index(client_id)

        if index.ntotal == 0:
            return []

        # ✅ Optimize allowed_ids lookup
        allowed_set = set(map(str, allowed_ids)) if allowed_ids else None

        # 🔥 Optimized internal_k (BALANCED)
        if allowed_set:
            internal_k = min(index.ntotal, max(top_k * 3, top_k))
        else:
            internal_k = min(index.ntotal, top_k * 2)

        loop = asyncio.get_running_loop()

        scores, ids = await loop.run_in_executor(
            None,
            partial(index.search, prepared, internal_k),
        )

        meta = self._metadata_cache.get(client_id, {})

        results = []
        seen = set()

        for score, idx in zip(scores[0], ids[0]):
            if idx == -1:
                continue

            embedding_id = meta.get(int(idx))

            # 🔥 FIX: correct metadata extraction
            if isinstance(embedding_id, dict):
                embedding_id = embedding_id.get("embedding_id")

            if not embedding_id:
                continue

            embedding_id = str(embedding_id)

            # ✅ filtering
            if allowed_set and embedding_id not in allowed_set:
                continue

            if embedding_id in seen:
                continue

            results.append((embedding_id, float(score)))
            seen.add(embedding_id)

            # 🔥 EARLY EXIT (IMPORTANT)
            if len(results) >= top_k:
                break

        return results
    # ------------------------------------------------------------------
    # Reset Client Store
    # ------------------------------------------------------------------
    async def delete_by_filter(self, client_id: str, filters: dict):

        import numpy as np

        if "document_id" not in filters:
            return

        doc_id = str(filters["document_id"])

        async with self._lock(client_id):

            index, paths = await self._get_index(client_id)
            meta = self._metadata_cache.get(client_id, {})

            to_remove = []

            # ─────────────────────────────────────
            # 🔥 FIX: Safe handling of metadata values
            # ─────────────────────────────────────
            for idx, value in meta.items():

                try:
                    # Case 1: dict (unexpected but happening)
                    if isinstance(value, dict):
                        eid = str(
                            value.get("id")
                            or value.get("embedding_id")
                            or ""
                        )

                    # Case 2: already string (expected)
                    else:
                        eid = str(value)

                    if not eid:
                        continue

                    if eid.startswith(f"{doc_id}:"):
                        to_remove.append(idx)

                except Exception as e:
                    logger.warning(
                        "vector_cleanup_skip_invalid_meta",
                        extra={"idx": idx, "value": str(value), "error": str(e)},
                    )
                    continue

            if not to_remove:
                logger.info(
                    "vector_cleanup_no_match",
                    extra={"client_id": client_id, "document_id": doc_id},
                )
                return

            # ─────────────────────────────────────
            # Remove from FAISS index
            # ─────────────────────────────────────
            remove_ids = np.array(to_remove, dtype="int64")

            try:
                index.remove_ids(remove_ids)
            except Exception:
                logger.exception("faiss_remove_failed")
                raise

            # ─────────────────────────────────────
            # Remove from metadata cache
            # ─────────────────────────────────────
            for rid in to_remove:
                meta.pop(rid, None)

            # ─────────────────────────────────────
            # Persist changes
            # ─────────────────────────────────────
            loop = asyncio.get_running_loop()

            await loop.run_in_executor(
                None,
                partial(self._save_index_sync, paths, index, meta),
            )

            logger.info(
                "vector_cleanup",
                extra={
                    "client_id": client_id,
                    "document_id": doc_id,
                    "removed_vectors": len(to_remove),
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
