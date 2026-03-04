# from __future__ import annotations
#
# import asyncio
# from dataclasses import dataclass
# from functools import partial
# from time import perf_counter
#
# from sqlalchemy import select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.db.models import ContentTypeEnum, DocumentChunk, RetrievalTrace
# from app.schemas.document import DocumentChunkResponse
# from app.rag.embeddings import embed_texts
# from app.rag.vector_store import vector_store
#
#
# INTENT_FILTER_MAP: dict[str, list[ContentTypeEnum]] = {
#     "pricing": [ContentTypeEnum.pricing],
#     "product_inquiry": [ContentTypeEnum.product_detail, ContentTypeEnum.faq],
#     "support": [ContentTypeEnum.faq, ContentTypeEnum.policy],
#     "contact": [ContentTypeEnum.contact],
#     "lead_capture": [],
#     "general": [],
# }
#
#
# @dataclass(slots=True)
# class RetrievalRequest:
#     query: str
#     client_id: str
#     session_id: str
#     message_id: int
#     intent: str
#     fsm_state: str | None
#     top_k: int = 5
#
#
# @dataclass(slots=True)
# class RetrievalResult:
#     chunks: list[DocumentChunkResponse]
#     scores: list[float]
#     trace_id: int
#     retrieval_ms: int
#
#
# async def _get_candidates(
#     db: AsyncSession,
#     *,
#     client_id: str,
#     top_k: int,
#     content_types: list[ContentTypeEnum] | None,
# ) -> list[tuple[str, int]]:
#     """Return candidate (embedding_id, chunk_id) rows for scoped retrieval."""
#     stmt = (
#         select(DocumentChunk.embedding_id, DocumentChunk.id)
#         .where(
#             DocumentChunk.client_id == client_id,
#             DocumentChunk.deleted_at.is_(None),
#             DocumentChunk.embedding_id.is_not(None),
#         )
#         .limit(max(top_k * 10, top_k))
#     )
#
#     if content_types:
#         stmt = stmt.where(DocumentChunk.content_type.in_(content_types))
#
#     rows = (await db.execute(stmt)).all()
#     return [(str(embedding_id), int(chunk_id)) for embedding_id, chunk_id in rows if embedding_id]
#
#
# async def _search_faiss_scoped(
#     *,
#     client_id: str,
#     query: str,
#     candidate_embedding_ids: list[str],
#     top_k: int,
# ) -> list[tuple[str, float]]:
#     """
#     Search FAISS but only return matches whose embedding_id is in candidate_embedding_ids.
#
#     Note: this uses vector_store metadata as the embedding-id source. If metadata does not
#     currently contain embedding IDs, scoped search may return no matches until ingestion writes
#     embedding IDs to FAISS metadata.
#     """
#     if not candidate_embedding_ids:
#         return []
#
#     index = await vector_store.load_index(client_id)
#     if index.ntotal == 0:
#         return []
#
#     metadata = vector_store.metadata.get(client_id, [])
#     if not metadata:
#         return []
#
#     allowed = set(candidate_embedding_ids)
#     allowed_positions = {idx for idx, embedding_id in enumerate(metadata) if embedding_id in allowed}
#     if not allowed_positions:
#         return []
#
#     loop = asyncio.get_running_loop()
#     query_vector = await loop.run_in_executor(None, partial(embed_texts, [query]))
#     # Ask for more than top_k so we can filter by allowed positions.
#     search_k = min(index.ntotal, max(top_k * 10, top_k))
#     scores, ids = await loop.run_in_executor(None, partial(index.search, query_vector, search_k))
#
#     scoped_results: list[tuple[str, float]] = []
#     for score, idx in zip(scores[0], ids[0], strict=False):
#         if idx == -1 or idx not in allowed_positions:
#             continue
#         scoped_results.append((str(metadata[idx]), float(score)))
#         if len(scoped_results) >= top_k:
#             break
#
#     return scoped_results
#
#
# async def retrieve_with_trace(db: AsyncSession, request: RetrievalRequest) -> RetrievalResult:
#     """Metadata-first retrieval + RetrievalTrace persistence (single-session unit of work)."""
#     started = perf_counter()
#
#     intent_filters = INTENT_FILTER_MAP.get(request.intent, [])
#
#     used_fallback = False
#     candidates = await _get_candidates(
#         db,
#         client_id=request.client_id,
#         top_k=request.top_k,
#         content_types=intent_filters if intent_filters else None,
#     )
#
#     if intent_filters and not candidates:
#         used_fallback = True
#         candidates = await _get_candidates(
#             db,
#             client_id=request.client_id,
#             top_k=request.top_k,
#             content_types=None,
#         )
#
#     candidate_embedding_ids = [embedding_id for embedding_id, _ in candidates]
#     search_results = await _search_faiss_scoped(
#         client_id=request.client_id,
#         query=request.query,
#         candidate_embedding_ids=candidate_embedding_ids,
#         top_k=request.top_k,
#     )
#
#     result_embedding_ids = [embedding_id for embedding_id, _ in search_results]
#     score_map = {embedding_id: score for embedding_id, score in search_results}
#
#     chunks: list[DocumentChunkResponse] = []
#     scores: list[float] = []
#
#     if result_embedding_ids:
#         chunk_rows = (
#             await db.execute(
#                 select(DocumentChunk).where(
#                     DocumentChunk.client_id == request.client_id,
#                     DocumentChunk.deleted_at.is_(None),
#                     DocumentChunk.embedding_id.in_(result_embedding_ids),
#                 )
#             )
#         ).scalars().all()
#
#         by_embedding_id = {str(chunk.embedding_id): chunk for chunk in chunk_rows if chunk.embedding_id}
#         for embedding_id in result_embedding_ids:
#             chunk = by_embedding_id.get(embedding_id)
#             if chunk is None:
#                 continue
#             chunks.append(DocumentChunkResponse.model_validate(chunk))
#             scores.append(score_map[embedding_id])
#
#     retrieval_ms = max(int((perf_counter() - started) * 1000), 0)
#
#     trace = RetrievalTrace(
#         session_id=request.session_id,
#         message_id=request.message_id,
#         client_id=request.client_id,
#         query_text=request.query,
#         intent=request.intent,
#         fsm_state=request.fsm_state,
#         filters_applied={
#             "content_types": [value.value for value in intent_filters],
#             "used_fallback_unfiltered": used_fallback,
#             "candidate_count": len(candidates),
#         },
#         chunk_ids=[chunk.id for chunk in chunks],
#         scores=scores,
#         top_k=request.top_k,
#         retrieval_ms=retrieval_ms,
#     )
#     db.add(trace)
#     await db.flush()
#
#     return RetrievalResult(
#         chunks=chunks,
#         scores=scores,
#         trace_id=int(trace.id),
#         retrieval_ms=retrieval_ms,
#     )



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


async def _search_faiss_scoped(
    *,
    client_id: str,
    query: str,
    candidate_embedding_ids: list[str],
    top_k: int,
) -> list[tuple[str, float]]:
    """
    Run FAISS similarity search scoped to candidate_embedding_ids only.

    Steps:
      1. Load FAISS index for this tenant
      2. Embed query
      3. Search index for top_k * multiplier results
      4. Filter results to only those in candidate_embedding_ids
      5. Return top_k (embedding_id, score) pairs

    Returns empty list if:
      - No candidates provided
      - Index is empty
      - Metadata is missing
      - Embedding fails
      - FAISS search errors
    """
    if not candidate_embedding_ids:
        return []

    try:
        index = await vector_store.load_index(client_id)
    except Exception as exc:
        logger.error("Failed to load FAISS index for client_id=%s: %s", client_id, exc)
        return []

    if index.ntotal == 0:
        logger.debug("FAISS index is empty for client_id=%s", client_id)
        return []

    metadata: list[str] = vector_store.metadata.get(client_id, [])
    if not metadata:
        logger.warning(
            "FAISS metadata missing for client_id=%s — "
            "chunks may not have been indexed yet.",
            client_id,
        )
        return []

    # Build position → embedding_id lookup for allowed candidates
    allowed = set(candidate_embedding_ids)
    allowed_positions: dict[int, str] = {
        idx: embedding_id
        for idx, embedding_id in enumerate(metadata)
        if embedding_id in allowed
    }

    if not allowed_positions:
        logger.debug(
            "No FAISS positions matched candidate_embedding_ids for client_id=%s "
            "(candidates=%d, metadata_size=%d)",
            client_id, len(candidate_embedding_ids), len(metadata),
        )
        return []

    # Embed query
    query_vector = await _embed_query(query)
    if query_vector is None:
        return []

    # FAISS search in executor — CPU-bound
    search_k = min(index.ntotal, top_k * _CANDIDATE_MULTIPLIER)
    loop = asyncio.get_running_loop()
    try:
        scores, ids = await loop.run_in_executor(
            None,
            partial(index.search, query_vector, search_k),
        )
    except Exception as exc:
        logger.exception(
            "FAISS search failed for client_id=%s query_len=%d: %s",
            client_id, len(query), exc,
        )
        return []

    # Filter results to candidates only, preserving score order
    scoped_results: list[tuple[str, float]] = []
    for score, idx in zip(scores[0], ids[0], strict=False):
        if idx == -1:
            continue  # FAISS returns -1 for padding
        embedding_id = allowed_positions.get(int(idx))
        if embedding_id is None:
            continue
        scoped_results.append((embedding_id, float(score)))
        if len(scoped_results) >= top_k:
            break

    return scoped_results


# ── Main retrieval entry point ─────────────────────────────────────────────────

async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
) -> RetrievalResult:
    """
    Run metadata-filtered vector retrieval and persist a RetrievalTrace.

    Returns RetrievalResult with matched chunks, scores, trace_id, and latency.
    Never raises — on any failure returns empty chunks with trace recorded.
    """
    started = perf_counter()

    intent_filters = INTENT_FILTER_MAP.get(request.intent, [])

    # ── Phase 1: DB candidate fetch ───────────────────────────────────────────
    used_fallback = False
    candidates = await _get_candidates(
        db,
        client_id=request.client_id,
        top_k=request.top_k,
        content_types=intent_filters if intent_filters else None,
    )

    # If intent-filtered search returned no candidates, fall back to unfiltered
    if intent_filters and not candidates:
        used_fallback = True
        logger.info(
            "Retrieval fallback to unfiltered: client_id=%s intent=%s",
            request.client_id, request.intent,
        )
        candidates = await _get_candidates(
            db,
            client_id=request.client_id,
            top_k=request.top_k,
            content_types=None,
        )

    if not candidates:
        logger.warning(
            "No retrieval candidates found: client_id=%s intent=%s "
            "(knowledge base may be empty or not yet indexed)",
            request.client_id, request.intent,
        )

    # ── Phase 2: FAISS vector search ──────────────────────────────────────────
    candidate_embedding_ids = [eid for eid, _ in candidates]
    search_results = await _search_faiss_scoped(
        client_id=request.client_id,
        query=request.query,
        candidate_embedding_ids=candidate_embedding_ids,
        top_k=request.top_k,
    )

    # ── Hydrate chunks from DB ─────────────────────────────────────────────────
    chunks: list[DocumentChunkResponse] = []
    scores: list[float] = []

    if search_results:
        result_embedding_ids = [eid for eid, _ in search_results]
        score_map = {eid: score for eid, score in search_results}

        chunk_rows = (
            await db.execute(
                select(DocumentChunk).where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    DocumentChunk.embedding_id.in_(result_embedding_ids),
                )
            )
        ).scalars().all()

        # Preserve FAISS score ordering
        by_embedding_id = {
            str(chunk.embedding_id): chunk
            for chunk in chunk_rows
            if chunk.embedding_id
        }

        for embedding_id in result_embedding_ids:
            chunk = by_embedding_id.get(embedding_id)
            if chunk is None:
                logger.warning(
                    "FAISS returned embedding_id=%s but no chunk found in DB "
                    "(stale index?): client_id=%s",
                    embedding_id, request.client_id,
                )
                continue
            chunks.append(DocumentChunkResponse.model_validate(chunk))
            scores.append(score_map[embedding_id])

    retrieval_ms = max(int((perf_counter() - started) * 1000), 0)

    logger.info(
        "Retrieval complete: client_id=%s intent=%s candidates=%d "
        "results=%d fallback=%s retrieval_ms=%d",
        request.client_id, request.intent, len(candidates),
        len(chunks), used_fallback, retrieval_ms,
    )

    # ── Persist RetrievalTrace ─────────────────────────────────────────────────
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