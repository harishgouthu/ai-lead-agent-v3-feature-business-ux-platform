from __future__ import annotations

import asyncio
from functools import partial

from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store


async def retrieve_context(client_id: str, query: str, top_k: int = 5, threshold: float = 0.3) -> list[str]:
    """Retrieve relevant chunks for a query.

    Guards are intentionally strict to avoid unnecessary model/index calls for
    clearly invalid inputs.
    """
    clean_query = (query or "").strip()
    if not client_id or not clean_query:
        return []

    k = max(1, int(top_k))
    score_threshold = min(1.0, max(-1.0, float(threshold)))

    loop = asyncio.get_running_loop()
    vector = await loop.run_in_executor(None, partial(embed_texts, [clean_query]))
    results = await vector_store.search(client_id, vector, top_k=k)
    return [chunk for chunk, score in results if score >= score_threshold]
