from __future__ import annotations

import asyncio
import json
from collections import OrderedDict, defaultdict
from functools import partial

import faiss
import numpy as np

from app.core.config import get_settings


class VectorStoreManager:
    def __init__(self, max_cache: int = 50) -> None:
        self.max_cache = max_cache
        self.cache: OrderedDict[str, faiss.IndexFlatIP] = OrderedDict()
        self.metadata: dict[str, list[str]] = {}
        self.locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.base = get_settings().data_dir / "vector_store"
        self.base.mkdir(parents=True, exist_ok=True)


    @staticmethod
    def _prepare_vectors(vectors: np.ndarray) -> np.ndarray:
        arr = np.asarray(vectors, dtype="float32")
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if arr.ndim != 2:
            raise ValueError("vectors must be a 2D float32 matrix")
        return np.ascontiguousarray(arr)

    async def load_index(self, client_id: str, dim: int = 384) -> faiss.IndexFlatIP:
        async with self.locks[client_id]:
            if client_id in self.cache:
                self.cache.move_to_end(client_id)
                return self.cache[client_id]

            idx_path = self.base / client_id / "index.faiss"
            meta_path = self.base / client_id / "meta.json"
            if idx_path.exists():
                loop = asyncio.get_running_loop()
                index = await loop.run_in_executor(None, partial(faiss.read_index, str(idx_path)))
                self.metadata[client_id] = json.loads(meta_path.read_text()) if meta_path.exists() else []
            else:
                index = faiss.IndexFlatIP(dim)
                self.metadata[client_id] = []

            self.cache[client_id] = index
            if len(self.cache) > self.max_cache:
                self.cache.popitem(last=False)
            return index

    async def save_index(self, client_id: str) -> None:
        async with self.locks[client_id]:
            index = self.cache[client_id]
            target = self.base / client_id
            target.mkdir(parents=True, exist_ok=True)
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, partial(faiss.write_index, index, str(target / "index.faiss")))
            (target / "meta.json").write_text(json.dumps(self.metadata.get(client_id, [])))

    async def reset_client(self, client_id: str) -> None:
        async with self.locks[client_id]:
            self.cache.pop(client_id, None)
            self.metadata.pop(client_id, None)
            target = self.base / client_id
            if (target / "index.faiss").exists():
                (target / "index.faiss").unlink()
            if (target / "meta.json").exists():
                (target / "meta.json").unlink()

    async def add(self, client_id: str, vectors: np.ndarray, chunks: list[str]) -> None:

        prepared = self._prepare_vectors(vectors)
        if len(prepared) != len(chunks):

        if len(vectors) != len(chunks):

            raise ValueError("vectors/chunks length mismatch")

        await self.load_index(client_id)
        async with self.locks[client_id]:
            index = self.cache[client_id]
            loop = asyncio.get_running_loop()

            await loop.run_in_executor(None, partial(index.add, prepared))

            await loop.run_in_executor(None, partial(index.add, vectors))

            self.metadata.setdefault(client_id, []).extend(chunks)

        await self.save_index(client_id)

    async def search(self, client_id: str, query_vector: np.ndarray, top_k: int = 5) -> list[tuple[str, float]]:

        prepared_query = self._prepare_vectors(query_vector)
        k = max(1, int(top_k))


        await self.load_index(client_id)
        async with self.locks[client_id]:
            index = self.cache[client_id]
            if index.ntotal == 0:
                return []
            loop = asyncio.get_running_loop()

            scores, ids = await loop.run_in_executor(None, partial(index.search, prepared_query, k))

            scores, ids = await loop.run_in_executor(None, partial(index.search, query_vector, top_k))

            meta = self.metadata.get(client_id, [])

        results: list[tuple[str, float]] = []
        for score, idx in zip(scores[0], ids[0], strict=False):
            if idx == -1 or idx >= len(meta):
                continue
            results.append((meta[idx], float(score)))
        return results


vector_store = VectorStoreManager(max_cache=50)
