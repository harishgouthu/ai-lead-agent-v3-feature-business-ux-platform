from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Dict, List, Tuple

import faiss
import numpy as np
from filelock import FileLock

from app.core.config import get_settings


class VectorStoreManager:
    """
    Enterprise-grade vector store
    Backward compatible with old API
    """

    def __init__(
        self,
        dim: int = 384,
        index_type: str = "flat",
    ):
        self.dim = dim
        self.index_type = index_type

        self.base: Path = get_settings().data_dir / "vector_store"
        self.base.mkdir(parents=True, exist_ok=True)

        self.cache: Dict[str, faiss.IndexIDMap2] = {}
        self.locks: Dict[str, asyncio.Lock] = {}

    # ============================================================
    # Internal Helpers
    # ============================================================

    def _get_async_lock(self, client_id: str) -> asyncio.Lock:
        if client_id not in self.locks:
            self.locks[client_id] = asyncio.Lock()
        return self.locks[client_id]

    def _create_index(self) -> faiss.IndexIDMap2:
        if self.index_type == "ivf":
            quantizer = faiss.IndexFlatIP(self.dim)
            index = faiss.IndexIVFFlat(quantizer, self.dim, 100)
            index.train(np.random.rand(1000, self.dim).astype("float32"))
        else:
            index = faiss.IndexFlatIP(self.dim)

        return faiss.IndexIDMap2(index)

    def _paths(self, client_id: str):
        root = self.base / client_id
        root.mkdir(parents=True, exist_ok=True)
        return {
            "index": root / "index.faiss",
            "meta": root / "meta.json",
            "wal": root / "wal.log",
            "lock": root / "index.lock",
        }

    @staticmethod
    def _prepare(vectors: np.ndarray) -> np.ndarray:
        arr = np.asarray(vectors, dtype="float32")
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if arr.ndim != 2:
            raise ValueError("vectors must be 2D")
        faiss.normalize_L2(arr)
        return np.ascontiguousarray(arr)

    # ============================================================
    # Backward-Compatible API
    # ============================================================

    async def load_index(self, client_id: str) -> faiss.IndexIDMap2:
        async with self._get_async_lock(client_id):

            if client_id in self.cache:
                return self.cache[client_id]

            paths = self._paths(client_id)

            with FileLock(str(paths["lock"])):
                if paths["index"].exists():
                    index = faiss.read_index(str(paths["index"]))
                else:
                    index = self._create_index()

            self.cache[client_id] = index
            return index

    async def save_index(self, client_id: str) -> None:
        async with self._get_async_lock(client_id):

            if client_id not in self.cache:
                return

            paths = self._paths(client_id)
            index = self.cache[client_id]

            with FileLock(str(paths["lock"])):

                # Snapshot backup
                if paths["index"].exists():
                    shutil.copy(paths["index"], paths["index"].with_suffix(".bak"))

                faiss.write_index(index, str(paths["index"]))

    async def reset_client(self, client_id: str) -> None:
        async with self._get_async_lock(client_id):

            self.cache.pop(client_id, None)

            paths = self._paths(client_id)

            with FileLock(str(paths["lock"])):
                for key in ["index", "meta", "wal"]:
                    if paths[key].exists():
                        paths[key].unlink()

    async def add(
        self,
        client_id: str,
        vectors: np.ndarray,
        chunks: List[str],
    ) -> None:

        prepared = self._prepare(vectors)

        if len(prepared) != len(chunks):
            raise ValueError("vectors/chunks length mismatch")

        index = await self.load_index(client_id)
        paths = self._paths(client_id)

        async with self._get_async_lock(client_id):
            with FileLock(str(paths["lock"])):

                start_id = index.ntotal
                ids = np.arange(start_id, start_id + len(prepared)).astype("int64")

                index.add_with_ids(prepared, ids)

                meta = {}
                if paths["meta"].exists():
                    meta = json.loads(paths["meta"].read_text())

                for i, chunk in zip(ids, chunks):
                    meta[str(int(i))] = chunk

                # Atomic metadata write
                tmp = paths["meta"].with_suffix(".tmp")
                tmp.write_text(json.dumps(meta))
                tmp.replace(paths["meta"])

                faiss.write_index(index, str(paths["index"]))

    async def search(
        self,
        client_id: str,
        query_vector: np.ndarray,
        top_k: int = 5,
    ) -> List[Tuple[str, float]]:

        prepared = self._prepare(query_vector)
        index = await self.load_index(client_id)
        paths = self._paths(client_id)

        async with self._get_async_lock(client_id):
            with FileLock(str(paths["lock"])):

                if index.ntotal == 0:
                    return []

                scores, ids = index.search(prepared, max(1, int(top_k)))

                meta = {}
                if paths["meta"].exists():
                    meta = json.loads(paths["meta"].read_text())

        results = []
        for score, idx in zip(scores[0], ids[0]):
            if idx == -1:
                continue
            chunk = meta.get(str(int(idx)))
            if chunk:
                results.append((chunk, float(score)))

        return results


# ============================================================
# Restore expected global instance
# ============================================================

vector_store = VectorStoreManager()