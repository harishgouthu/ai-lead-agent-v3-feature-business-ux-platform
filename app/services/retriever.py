


from __future__ import annotations

"""
retriever.py — Metadata-Filtered RAG Retrieval Service

Implements a two-phase retrieval pipeline:
  Phase 1 — Metadata filter: fetch candidate chunks from DB filtered by
             content_type based on intent (pricing, faq, policy, etc.)
  Phase 2 — Vector search: run FAISS similarity search scoped to candidates

If intent-filtered candidates return zero results, automatically falls back
to unfiltered retrieval and records the fallback in the RetrievalTrace.

Every retrieval call persists a RetrievalTrace for quality tuning and
cross-tenant isolation audits.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from functools import partial
from time import perf_counter
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ContentTypeEnum, DocumentChunk, RetrievalTrace
from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store
from app.schemas.document import DocumentChunkResponse

logger = logging.getLogger(__name__)

# ── Intent → content_type filter map ──────────────────────────────────────────
# Maps normalized intent strings to the content types that should be searched.
# Empty list = no filter (search all content types).

INTENT_FILTER_MAP: dict[str, list[ContentTypeEnum]] = {
    "pricing":         [ContentTypeEnum.pricing],
    "product_inquiry": [ContentTypeEnum.product_detail, ContentTypeEnum.faq],
    "support":         [ContentTypeEnum.faq, ContentTypeEnum.policy],
    "contact":         [ContentTypeEnum.contact],
    "lead_capture":    [],  # No retrieval during lead collection (handled by orchestrator)
    "general":         [],  # Search all types
}

# Candidate pool multiplier — fetch top_k * _CANDIDATE_MULTIPLIER from DB
# to give FAISS enough candidates to rank before applying top_k cutoff.
_CANDIDATE_MULTIPLIER = 10


# ── Dataclasses ────────────────────────────────────────────────────────────────

@dataclass(slots=True)
class RetrievalRequest:
    query:      str
    client_id:  str
    session_id: str
    message_id: int
    intent:     str
    fsm_state:  str | None
    top_k:      int = 5


@dataclass(slots=True)
class RetrievalResult:
    chunks:       list[DocumentChunkResponse]
    scores:       list[float]
    trace_id:     int
    retrieval_ms: int


# ── Phase 1: DB candidate fetch ────────────────────────────────────────────────

async def _get_candidates(
    db: AsyncSession,
    *,
    client_id: str,
    top_k: int,
    content_types: list[ContentTypeEnum] | None,
) -> list[tuple[str, int]]:
    """
    Fetch (embedding_id, chunk_id) pairs from DB scoped to this tenant.
    Applies content_type filter when provided.
    Returns up to top_k * _CANDIDATE_MULTIPLIER rows for FAISS to rank.
    """
    stmt = (
        select(DocumentChunk.embedding_id, DocumentChunk.id)
        .where(
            DocumentChunk.client_id == client_id,
            DocumentChunk.deleted_at.is_(None),
            DocumentChunk.embedding_id.is_not(None),
        )
        .limit(top_k * _CANDIDATE_MULTIPLIER)
    )

    if content_types:
        stmt = stmt.where(DocumentChunk.content_type.in_(content_types))

    rows = (await db.execute(stmt)).all()
    return [
        (str(embedding_id), int(chunk_id))
        for embedding_id, chunk_id in rows
        if embedding_id
    ]


# ── Phase 2: FAISS vector search ───────────────────────────────────────────────

async def _embed_query(query: str) -> np.ndarray | None:
    """
    Embed the query string in a thread pool executor to avoid blocking the event loop.
    Returns None if embedding fails — caller falls back to empty results.
    """
    loop = asyncio.get_running_loop()
    try:
        vectors = await loop.run_in_executor(None, partial(embed_texts, [query]))
        if vectors is None or len(vectors) == 0:
            logger.error("embed_texts returned empty result for query (length=%d)", len(query))
            return None
        arr = np.array(vectors, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        return arr
    except Exception as exc:
        logger.exception("Query embedding failed: %s", exc)
        return None


async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
) -> RetrievalResult:
    """
    Clean retrieval pipeline matching current VectorStoreManager design.

    Pipeline:
        1. Load candidate chunk embedding IDs from DB (tenant + intent scoped)
        2. Embed query and rank candidates via FAISS similarity search
        3. Fetch real DocumentChunk rows by embedding_id
        4. Persist RetrievalTrace

    Never raises — returns empty result on failure.
    """
    started = perf_counter()

    intent_filters = INTENT_FILTER_MAP.get(request.intent, [])
    used_fallback = False

    try:
        # ── Phase 1: DB candidates (tenant + intent filters) ────────────────
        candidates = await _get_candidates(
            db,
            client_id=request.client_id,
            top_k=request.top_k,
            content_types=intent_filters or None,
        )

        if not candidates and intent_filters:
            used_fallback = True
            candidates = await _get_candidates(
                db,
                client_id=request.client_id,
                top_k=request.top_k,
                content_types=None,
            )

        candidate_embedding_ids = [embedding_id for embedding_id, _ in candidates]

        if not candidate_embedding_ids:
            retrieval_ms = max(int((perf_counter() - started) * 1000), 0)
            trace = RetrievalTrace(
                session_id=request.session_id,
                message_id=request.message_id,
                client_id=request.client_id,
                query_text=request.query,
                intent=request.intent,
                fsm_state=request.fsm_state,
                filters_applied={
                    "content_types": [ct.value for ct in intent_filters],
                    "used_fallback_unfiltered": used_fallback,
                    "candidate_count": 0,
                },
                chunk_ids=[],
                scores=[],
                top_k=request.top_k,
                retrieval_ms=retrieval_ms,
            )
            db.add(trace)
            await db.flush()
            return RetrievalResult([], [], int(trace.id) if trace.id else 0, retrieval_ms)

        # ── Phase 2: Embed query + FAISS search ──────────────────────────────
        query_vector = await _embed_query(request.query)
        if query_vector is None:
            return RetrievalResult([], [], 0, 0)

        search_results = await vector_store.search(
            client_id=request.client_id,
            query_vector=query_vector,
            top_k=max(request.top_k * _CANDIDATE_MULTIPLIER, request.top_k),
        )

        candidate_set = set(candidate_embedding_ids)
        ranked_embedding_scores: list[tuple[str, float]] = []
        seen_embedding_ids: set[str] = set()

        for embedding_id, score in search_results:
            if embedding_id not in candidate_set or embedding_id in seen_embedding_ids:
                continue
            ranked_embedding_scores.append((embedding_id, float(score)))
            seen_embedding_ids.add(embedding_id)
            if len(ranked_embedding_scores) >= request.top_k:
                break

        embedding_ids_in_order = [embedding_id for embedding_id, _ in ranked_embedding_scores]
        if embedding_ids_in_order:
            chunk_rows = (
                await db.execute(
                    select(DocumentChunk).where(
                        DocumentChunk.client_id == request.client_id,
                        DocumentChunk.deleted_at.is_(None),
                        DocumentChunk.embedding_id.in_(embedding_ids_in_order),
                    )
                )
            ).scalars().all()
        else:
            chunk_rows = []

        row_by_embedding_id: dict[str, DocumentChunk] = {
            str(row.embedding_id): row
            for row in chunk_rows
            if row.embedding_id
        }

        chunks: list[DocumentChunkResponse] = []
        scores: list[float] = []
        for embedding_id, score in ranked_embedding_scores:
            row = row_by_embedding_id.get(embedding_id)
            if row is None:
                continue
            chunks.append(DocumentChunkResponse.model_validate(row))
            scores.append(score)

        logger.debug(
            "RAG retrieved_chunks=%d client_id=%s intent=%s",
            len(chunks),
            request.client_id,
            request.intent,
        )
        if chunks:
            logger.debug(
                "RAG first_chunk_preview=%s",
                chunks[0].content[:120].replace("\n", " "),
            )

        retrieval_ms = max(int((perf_counter() - started) * 1000), 0)

        trace = RetrievalTrace(
            session_id=request.session_id,
            message_id=request.message_id,
            client_id=request.client_id,
            query_text=request.query,
            intent=request.intent,
            fsm_state=request.fsm_state,
            filters_applied={
                "content_types": [ct.value for ct in intent_filters],
                "used_fallback_unfiltered": used_fallback,
                "candidate_count": len(candidate_embedding_ids),
            },
            chunk_ids=[int(chunk.id) for chunk in chunks],
            scores=scores,
            top_k=request.top_k,
            retrieval_ms=retrieval_ms,
        )

        db.add(trace)
        await db.flush()

        return RetrievalResult(
            chunks=chunks,
            scores=scores,
            trace_id=int(trace.id) if trace.id else 0,
            retrieval_ms=retrieval_ms,
        )

    except Exception as exc:
        logger.exception("Retrieval pipeline error: %s", exc)
        return RetrievalResult([], [], 0, 0)
