from __future__ import annotations

import asyncio
from dataclasses import dataclass
from functools import partial
from time import perf_counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ContentTypeEnum, DocumentChunk, RetrievalTrace
from app.schemas.document import DocumentChunkResponse
from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store


INTENT_FILTER_MAP: dict[str, list[ContentTypeEnum]] = {
    "pricing": [ContentTypeEnum.pricing],
    "product_inquiry": [ContentTypeEnum.product_detail, ContentTypeEnum.faq],
    "support": [ContentTypeEnum.faq, ContentTypeEnum.policy],
    "contact": [ContentTypeEnum.contact],
    "lead_capture": [],
    "general": [],
}


@dataclass(slots=True)
class RetrievalRequest:
    query: str
    client_id: str
    session_id: str
    message_id: int
    intent: str
    fsm_state: str | None
    top_k: int = 5


@dataclass(slots=True)
class RetrievalResult:
    chunks: list[DocumentChunkResponse]
    scores: list[float]
    trace_id: int
    retrieval_ms: int


async def _get_candidates(
    db: AsyncSession,
    *,
    client_id: str,
    top_k: int,
    content_types: list[ContentTypeEnum] | None,
) -> list[tuple[str, int]]:
    """Return candidate (embedding_id, chunk_id) rows for scoped retrieval."""
    stmt = (
        select(DocumentChunk.embedding_id, DocumentChunk.id)
        .where(
            DocumentChunk.client_id == client_id,
            DocumentChunk.deleted_at.is_(None),
            DocumentChunk.embedding_id.is_not(None),
        )
        .limit(max(top_k * 10, top_k))
    )

    if content_types:
        stmt = stmt.where(DocumentChunk.content_type.in_(content_types))

    rows = (await db.execute(stmt)).all()
    return [(str(embedding_id), int(chunk_id)) for embedding_id, chunk_id in rows if embedding_id]


async def _search_faiss_scoped(
    *,
    client_id: str,
    query: str,
    candidate_embedding_ids: list[str],
    top_k: int,
) -> list[tuple[str, float]]:
    """
    Search FAISS but only return matches whose embedding_id is in candidate_embedding_ids.

    Note: this uses vector_store metadata as the embedding-id source. If metadata does not
    currently contain embedding IDs, scoped search may return no matches until ingestion writes
    embedding IDs to FAISS metadata.
    """
    if not candidate_embedding_ids:
        return []

    index = await vector_store.load_index(client_id)
    if index.ntotal == 0:
        return []

    metadata = vector_store.metadata.get(client_id, [])
    if not metadata:
        return []

    allowed = set(candidate_embedding_ids)
    allowed_positions = {idx for idx, embedding_id in enumerate(metadata) if embedding_id in allowed}
    if not allowed_positions:
        return []

    loop = asyncio.get_running_loop()
    query_vector = await loop.run_in_executor(None, partial(embed_texts, [query]))
    # Ask for more than top_k so we can filter by allowed positions.
    search_k = min(index.ntotal, max(top_k * 10, top_k))
    scores, ids = await loop.run_in_executor(None, partial(index.search, query_vector, search_k))

    scoped_results: list[tuple[str, float]] = []
    for score, idx in zip(scores[0], ids[0], strict=False):
        if idx == -1 or idx not in allowed_positions:
            continue
        scoped_results.append((str(metadata[idx]), float(score)))
        if len(scoped_results) >= top_k:
            break

    return scoped_results


async def retrieve_with_trace(db: AsyncSession, request: RetrievalRequest) -> RetrievalResult:
    """Metadata-first retrieval + RetrievalTrace persistence (single-session unit of work)."""
    started = perf_counter()

    intent_filters = INTENT_FILTER_MAP.get(request.intent, [])

    used_fallback = False
    candidates = await _get_candidates(
        db,
        client_id=request.client_id,
        top_k=request.top_k,
        content_types=intent_filters if intent_filters else None,
    )

    if intent_filters and not candidates:
        used_fallback = True
        candidates = await _get_candidates(
            db,
            client_id=request.client_id,
            top_k=request.top_k,
            content_types=None,
        )

    candidate_embedding_ids = [embedding_id for embedding_id, _ in candidates]
    search_results = await _search_faiss_scoped(
        client_id=request.client_id,
        query=request.query,
        candidate_embedding_ids=candidate_embedding_ids,
        top_k=request.top_k,
    )

    result_embedding_ids = [embedding_id for embedding_id, _ in search_results]
    score_map = {embedding_id: score for embedding_id, score in search_results}

    chunks: list[DocumentChunkResponse] = []
    scores: list[float] = []

    if result_embedding_ids:
        chunk_rows = (
            await db.execute(
                select(DocumentChunk).where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    DocumentChunk.embedding_id.in_(result_embedding_ids),
                )
            )
        ).scalars().all()

        by_embedding_id = {str(chunk.embedding_id): chunk for chunk in chunk_rows if chunk.embedding_id}
        for embedding_id in result_embedding_ids:
            chunk = by_embedding_id.get(embedding_id)
            if chunk is None:
                continue
            chunks.append(DocumentChunkResponse.model_validate(chunk))
            scores.append(score_map[embedding_id])

    retrieval_ms = max(int((perf_counter() - started) * 1000), 0)

    trace = RetrievalTrace(
        session_id=request.session_id,
        message_id=request.message_id,
        client_id=request.client_id,
        query_text=request.query,
        intent=request.intent,
        fsm_state=request.fsm_state,
        filters_applied={
            "content_types": [value.value for value in intent_filters],
            "used_fallback_unfiltered": used_fallback,
            "candidate_count": len(candidates),
        },
        chunk_ids=[chunk.id for chunk in chunks],
        scores=scores,
        top_k=request.top_k,
        retrieval_ms=retrieval_ms,
    )
    db.add(trace)
    await db.flush()

    return RetrievalResult(
        chunks=chunks,
        scores=scores,
        trace_id=int(trace.id),
        retrieval_ms=retrieval_ms,
    )
