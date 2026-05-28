

from __future__ import annotations

"""
rag/retriever.py(new) — RAG Context Retrieval

Embeds a query and retrieves the most relevant document chunks
from the tenant-scoped vector store.

Pipeline:
  query string → embed → vector search → score filter → list[str]
"""

import asyncio
import logging
from functools import partial

from sqlalchemy import select

from app.db.models import DocumentChunk
from app.db.session import AsyncSessionLocal
from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store

logger = logging.getLogger(__name__)

_DEFAULT_TOP_K: int = 5
_DEFAULT_THRESHOLD: float = 0.3


async def retrieve_context(
    client_id: str,
    query: str,
    top_k: int = _DEFAULT_TOP_K,
    threshold: float = _DEFAULT_THRESHOLD,
) -> list[str]:
    """
    Embed `query` and return the top-k relevant chunks for `client_id`.

    Returns [] on invalid input, embedding failure, or no results above threshold.
    """
    clean_query = (query or "").strip()
    if not client_id or not clean_query:
        logger.debug(
            "retrieve_context skipped: empty client_id or query: "
            "client_id=%s query_len=%d",
            client_id, len(clean_query),
        )
        return []

    k = max(1, int(top_k))
    score_threshold = min(1.0, max(-1.0, float(threshold)))

    # ── Embed query ────────────────────────────────────────────────────────────
    # embed_texts() is CPU-bound — run in thread pool.
    # Returns List[List[float]] — take [0] for the single query vector.
    # BUG IN ORIGINAL: full list was passed to vector_store.search()
    # instead of the single vector at index [0].
    try:
        loop = asyncio.get_running_loop()
        vectors = await loop.run_in_executor(
            None, partial(embed_texts, [clean_query])
        )
    except Exception as exc:
        logger.error(
            "Embedding failed during retrieval: client_id=%s error=%s",
            client_id, exc,
        )
        return []

    if not vectors or not vectors[0]:
        logger.warning(
            "embed_texts returned empty result: client_id=%s query=%r",
            client_id, clean_query[:80],
        )
        return []

    query_vector: list[float] = vectors[0]  # ← single query → single vector

    # ── Vector search ──────────────────────────────────────────────────────────
    try:
        results: list[tuple[str, float]] = await vector_store.search(
            client_id, query_vector, top_k=k
        )
    except Exception as exc:
        logger.error(
            "Vector store search failed: client_id=%s error=%s",
            client_id, exc,
        )
        return []

    # ── Score filter ───────────────────────────────────────────────────────────
    scored_embedding_ids = [
        (embedding_id, score)
        for embedding_id, score in results
        if score >= score_threshold
    ]

    ordered_embedding_ids = [embedding_id for embedding_id, _ in scored_embedding_ids]
    if not ordered_embedding_ids:
        filtered: list[str] = []
    else:
        async with AsyncSessionLocal() as db:
            chunk_rows = (
                await db.execute(
                    select(DocumentChunk).where(
                        DocumentChunk.client_id == client_id,
                        DocumentChunk.deleted_at.is_(None),
                        DocumentChunk.embedding_id.in_(ordered_embedding_ids),
                    )
                )
            ).scalars().all()

        content_by_embedding_id = {
            str(row.embedding_id): row.content
            for row in chunk_rows
            if row.embedding_id and row.content
        }
        filtered = [
            content_by_embedding_id[embedding_id]
            for embedding_id in ordered_embedding_ids
            if embedding_id in content_by_embedding_id
        ]

    logger.info(
        "Retrieval complete: client_id=%s query_len=%d "
        "candidates=%d returned=%d threshold=%.2f",
        client_id, len(clean_query), len(results), len(filtered), score_threshold,
    )

    if not filtered:
        logger.warning(
            "No chunks above threshold: client_id=%s threshold=%.2f best_score=%.4f",
            client_id, score_threshold,
            max((s for _, s in results), default=0.0),
        )

    return filtered
