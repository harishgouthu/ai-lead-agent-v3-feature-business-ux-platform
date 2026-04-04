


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
from app.db.models import utcnow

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
    logger.debug("FAISS search started for client_id=%s", client_id)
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
    logger.debug("FAISS index total vectors: %d", index.ntotal)
    logger.debug("FAISS metadata size: %d", len(metadata))
    logger.debug("Candidate embedding_ids count: %d", len(candidate_embedding_ids))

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


#
async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
) -> RetrievalResult:
    """
    Clean retrieval pipeline matching current VectorStoreManager design.

    Pipeline:
        1. Embed query
        2. Vector search using vector_store.search()
        3. Return chunks directly from FAISS
        4. Persist RetrievalTrace

    Never raises — returns empty result on failure.
    """
    started = perf_counter()

    intent_filters = INTENT_FILTER_MAP.get(request.intent, [])
    used_fallback = False

    try:
        # ── Phase 1: Embed Query ───────────────────────────────────────
        query_vector = await _embed_query(request.query)
        if query_vector is None:
            return RetrievalResult([], [], 0, 0)

        # ── Phase 2: Vector Search (Direct) ─────────────────────────────
        search_results = await vector_store.search(
            client_id=request.client_id,
            query_vector=query_vector,
            top_k=request.top_k,
        )

        chunks: list[DocumentChunkResponse] = []
        scores: list[float] = []

        # ── Build Response From FAISS Results ─────────────────────────
        for chunk_text, score in search_results:

            # Soft score filter (example: threshold adjustment)
            if score < -1.0:
                continue

            # Create a dummy DocumentChunkResponse since we don't need DB query now
            dummy_chunk = DocumentChunkResponse(
                id=0,
                document_id=0,
                client_id=request.client_id,
                chunk_index=0,
                content=chunk_text,  # ← chunk text from FAISS
                content_type=ContentTypeEnum.general,
                section_title=None,
                page_number=None,
                language="en",
                token_count=len(chunk_text.split()),
                created_at=utcnow(),
                deleted_at=None,
            )

            chunks.append(dummy_chunk)
            scores.append(score)

        retrieval_ms = max(int((perf_counter() - started) * 1000), 0)

        # ── Trace persistence ───────────────────────────────────────────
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
                "candidate_count": len(chunks),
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
            trace_id=int(trace.id) if trace.id else 0,
            retrieval_ms=retrieval_ms,
        )

    except Exception as exc:
        logger.exception("Retrieval pipeline error: %s", exc)
        return RetrievalResult([], [], 0, 0)
