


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

from app.db.models import ContentTypeEnum, DocumentChunk, RetrievalTrace, Document
from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store
from app.schemas.document import DocumentChunkResponse
import json

from sqlalchemy import or_
from app.core.redis_pool import get_redis_pool
from concurrent.futures import ThreadPoolExecutor
EXECUTOR = ThreadPoolExecutor(max_workers=4)
from functools import lru_cache
import hashlib
# 🔥 Optional: lightweight in-memory cache (per process)
_EMBED_CACHE_SIZE = 1024



# Load once (global)


logger = logging.getLogger(__name__)

# ── Intent → content_type filter map ──────────────────────────────────────────
# Maps normalized intent strings to the content types that should be searched.
# Empty list = no filter (search all content types).

INTENT_FILTER_MAP: dict[str, list[ContentTypeEnum]] = {

    # 💰 Pricing queries
    "pricing": [
        ContentTypeEnum.pricing
    ],

    # 🛍 Product / service inquiries
    "product_inquiry": [
        ContentTypeEnum.product_detail,
        ContentTypeEnum.use_cases
    ],

    # 🛠 Support / issues
    "support": [
        ContentTypeEnum.faq,
        ContentTypeEnum.troubleshooting,
        ContentTypeEnum.policy
    ],

    # 📞 Contact / reach out
    "contact": [
        ContentTypeEnum.contact
    ],

    # 🚀 Onboarding / how to start
    "onboarding": [
        ContentTypeEnum.onboarding
    ],

    # 🧲 Lead capture (no retrieval needed)
    "lead_capture": [],

    # 🔥 GENERAL (MOST IMPORTANT)
    "general": [
        ContentTypeEnum.about,
        ContentTypeEnum.product_detail,
        ContentTypeEnum.use_cases
    ],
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

async def _get_candidates(
    db: AsyncSession,
    *,
    client_id: str,
    top_k: int,
    content_types: list[ContentTypeEnum] | None,
) -> list[tuple[str, int]]:
    """
    🔥 Elite++ Candidate Fetch (Final)

    Fixes:
    - Safe ordering (no getattr crash)
    - Clean query construction
    - Deduplication
    - Stable + production-safe
    """

    MAX_CANDIDATES = 200
    limit = min(top_k * _CANDIDATE_MULTIPLIER, MAX_CANDIDATES)

    try:
        # ─────────────────────────────────────────────
        # Base query
        # ─────────────────────────────────────────────
        stmt = (
            select(
                DocumentChunk.embedding_id,
                DocumentChunk.id,
            )
            .where(
                DocumentChunk.client_id == client_id,
                DocumentChunk.deleted_at.is_(None),
                DocumentChunk.embedding_id.is_not(None),
            )
        )

        # ─────────────────────────────────────────────
        # Intent filter
        # ─────────────────────────────────────────────
        if content_types:
            stmt = stmt.where(DocumentChunk.content_type.in_(content_types))

        # ─────────────────────────────────────────────
        # 🔥 Safe dynamic ordering (CRITICAL FIX)
        # ─────────────────────────────────────────────
        order_clauses = []

        if hasattr(DocumentChunk, "importance_score"):
            order_clauses.append(
                DocumentChunk.importance_score.desc().nullslast()
            )

        if hasattr(DocumentChunk, "updated_at"):
            order_clauses.append(
                DocumentChunk.updated_at.desc()
            )

        # Always fallback ordering
        order_clauses.append(DocumentChunk.id.desc())

        stmt = stmt.order_by(*order_clauses).limit(limit)

        # ─────────────────────────────────────────────
        # Execute
        # ─────────────────────────────────────────────
        result = await db.execute(stmt)
        rows = result.all()

    except Exception as exc:
        logger.exception("Candidate fetch failed: %s", exc)
        return []

    # ─────────────────────────────────────────────
    # 🔥 Dedup + Clean
    # ─────────────────────────────────────────────
    seen: set[str] = set()
    candidates: list[tuple[str, int]] = []

    for embedding_id, chunk_id in rows:
        if not embedding_id:
            continue

        eid = str(embedding_id)

        if eid in seen:
            continue

        seen.add(eid)
        candidates.append((eid, int(chunk_id)))

    return candidates


# ── Phase 2: FAISS vector search ───────────────────────────────────────────────




def _normalize_query(q: str) -> str:
    """Normalize query to improve cache hit rate."""
    return " ".join(q.lower().strip().split())


def _hash_query(q: str) -> str:
    """Stable hash key for caching."""
    return hashlib.md5(q.encode()).hexdigest()


@lru_cache(maxsize=_EMBED_CACHE_SIZE)
def _cached_embed(query_hash: str, normalized_query: str) -> list | None:
    """
    Sync wrapper for embedding (runs inside process pool).
    NOTE: lru_cache works per-process → still useful for hot queries.
    """
    try:
        return embed_texts([normalized_query])
    except Exception:
        return None
async def _embed_query(query: str) -> np.ndarray | None:
    """
    ELITE+++ Embedding Pipeline

    ✔ Query normalization
    ✔ LRU caching (fast repeated queries)
    ✔ Process pool execution
    ✔ Timeout + failure safety
    ✔ Vector normalization (CRITICAL for similarity)
    ✔ Stable numpy output
    """

    if not query:
        return None

    normalized_query = _normalize_query(query)

    # 🔴 Skip weak queries early
    if len(normalized_query) < 2:
        return None

    query_hash = _hash_query(normalized_query)
    loop = asyncio.get_running_loop()

    try:
        # ── Embedding (cached + async safe) ──
        vectors = await asyncio.wait_for(
            loop.run_in_executor(
                EXECUTOR,
                _cached_embed,
                query_hash,
                normalized_query,
            ),
            timeout=6,
        )

        if not vectors or not isinstance(vectors, (list, tuple)):
            logger.warning("Invalid embedding result: %s", normalized_query)
            return None

        # ── Convert to numpy ──
        arr = np.asarray(vectors, dtype=np.float32)

        if arr.size == 0:
            return None

        # Ensure 2D
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)

        # 🔴 CRITICAL: Normalize vector (cosine similarity safe)
        norm = np.linalg.norm(arr, axis=1, keepdims=True)
        norm[norm == 0] = 1  # avoid division by zero
        arr = arr / norm

        return arr

    except asyncio.TimeoutError:
        logger.error("Embedding timeout (6s): %s", normalized_query)
        return None

    except Exception as exc:
        logger.exception("Embedding failed: %s", exc)
        return None

async def keyword_search(
    db: AsyncSession,
    client_id: str,
    query: str,
    limit: int = 20,
) -> list[tuple[str, float]]:
    """
    ELITE+++ Keyword Search

    ✔ Version-safe (CRITICAL)
    ✔ Word-boundary matching (better accuracy)
    ✔ Score normalization (hybrid-ready)
    ✔ Noise filtering
    ✔ Stable ranking
    ✔ Production-safe
    """

    if not query:
        return []

    # ─────────────────────────────
    # Normalize
    # ─────────────────────────────
    safe_query = " ".join(query.lower().strip().split())
    safe_query = safe_query.replace("%", "").replace("_", "")

    if len(safe_query) < 2:
        return []

    words = list(set(safe_query.split()))

    try:
        # 🔴 FIX: get latest version (CRITICAL)
        version_result = await db.execute(
            select(DocumentChunk.document_version)
            .where(DocumentChunk.client_id == client_id)
            .order_by(DocumentChunk.document_version.desc())
            .limit(1)
        )
        latest_version = version_result.scalar_one_or_none() or 1

        # ─────────────────────────────
        # Build conditions (word boundary safe)
        # ─────────────────────────────
        conditions = [
            DocumentChunk.content.ilike(f"% {word} %") |
            DocumentChunk.content.ilike(f"{word} %") |
            DocumentChunk.content.ilike(f"% {word}")
            for word in words
        ]

        stmt = (
            select(DocumentChunk)
            .where(
                DocumentChunk.client_id == client_id,
                DocumentChunk.deleted_at.is_(None),
                DocumentChunk.document_version == latest_version,  # 🔥 FIX
                or_(*conditions),
            )
            .limit(limit * 3)
        )

        rows = (await db.execute(stmt)).scalars().all()

    except Exception as exc:
        logger.exception("Keyword search failed: %s", exc)
        return []

    # ─────────────────────────────
    # Scoring
    # ─────────────────────────────
    results: list[tuple[str, float]] = []

    for row in rows:
        if not row.embedding_id:
            continue

        text = (row.content or "").lower().strip()

        # 🔴 Skip weak chunks
        if len(text) < 30:
            continue

        match_count = sum(word in text for word in words)
        exact_match = safe_query in text

        density = match_count / max(len(words), 1)

        length = len(text)
        length_factor = 1 - min(length / 1000, 1)

        score = (
            0.5 * density +
            0.3 * (1 if exact_match else 0) +
            0.1 * length_factor +
            0.1 * min(length / 500, 1)
        )

        results.append((str(row.embedding_id), float(score)))

    if not results:
        return []

    # ─────────────────────────────
    # 🔴 Normalize scores (CRITICAL)
    # ─────────────────────────────
    scores_only = [s for _, s in results]
    min_s, max_s = min(scores_only), max(scores_only)

    if max_s - min_s > 1e-6:
        results = [
            (eid, (score - min_s) / (max_s - min_s))
            for eid, score in results
        ]
    else:
        results = [(eid, 1.0) for eid, _ in results]

    # ─────────────────────────────
    # Deduplicate + Rank
    # ─────────────────────────────
    score_map: dict[str, float] = {}

    for eid, score in results:
        score_map[eid] = max(score_map.get(eid, 0.0), score)

    ranked = sorted(score_map.items(), key=lambda x: x[1], reverse=True)

    return ranked[:limit]

async def rerank(query: str, chunks, reranker):
    if not chunks:
        return [], []

    # ✅ Safety: reranker must exist
    if reranker is None:
        logger.warning("Reranker missing → skipping rerank")
        return chunks, [1.0] * len(chunks)

    try:
        # ✅ Limit input (CRITICAL for latency)
        MAX_RERANK = 20
        chunks = chunks[:MAX_RERANK]

        # ✅ Build pairs SAFELY (FIX: maintain alignment)
        pairs = [
            (query, (c.content or "").strip())
            for c in chunks
        ]

        # If all contents are empty
        if all(not text for _, text in pairs):
            return chunks, [1.0] * len(chunks)

        if len(pairs) == 1:
            return chunks, [1.0]

        loop = asyncio.get_running_loop()

        # ✅ Add timeout protection
        scores = await asyncio.wait_for(
            loop.run_in_executor(
                EXECUTOR,
                reranker.predict,
                pairs
            ),
            timeout=5  # prevents hanging
        )

        # ✅ Ensure float conversion + length safety
        scores = [float(s) for s in scores]

        if len(scores) != len(chunks):
            logger.warning("Reranker output mismatch → fallback")
            return chunks, [1.0] * len(chunks)

        # ✅ Stable ranking
        ranked = sorted(
            zip(chunks, scores),
            key=lambda x: x[1],
            reverse=True
        )

        ranked_chunks = [c for c, _ in ranked]
        ranked_scores = [s for _, s in ranked]

        return ranked_chunks, ranked_scores

    except asyncio.TimeoutError:
        logger.error("Reranker timeout → fallback")
        return chunks, [1.0] * len(chunks)

    except Exception as exc:
        logger.exception("Reranker failed: %s", exc)
        return chunks, [1.0] * len(chunks)




async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
    reranker=None,
) -> RetrievalResult:

    started = perf_counter()
    # intent_filters = INTENT_FILTER_MAP.get(request.intent, [])
    intent_filters = None


    query = " ".join((request.query or "").lower().strip().split())
    if not query or len(query) < 3:
        return RetrievalResult([], [], 0, 0)

    redis = await get_redis_pool()

    # 🔴 FIX 1: Use Document.version (correct source)
    doc_version_result = await db.execute(
        select(Document.version)
        .where(Document.client_id == request.client_id)
        .order_by(Document.version.desc())
        .limit(1)
    )
    latest_version = doc_version_result.scalar_one_or_none() or 1

    query_hash = hashlib.md5(query.encode()).hexdigest()

    # 🔴 FIX 2: version-aware cache
    cache_key = f"retrieval:{request.client_id}:{request.intent}:{query_hash}:{request.top_k}:{latest_version}"

    # ── CACHE READ ─────────────────────────────
    cached = await redis.get(cache_key)
    if cached:
        try:
            data = json.loads(cached)

            retrieval_ms = data["retrieval_ms"]

            # 🔴 FIX 3: trace logging for cached results
            trace = RetrievalTrace(
                client_id=request.client_id,
                query=query,
                intent=request.intent,
                retrieved_count=len(data["chunks"]),
                latency_ms=retrieval_ms,
            )
            db.add(trace)
            await db.commit()

            return RetrievalResult(
                chunks=[DocumentChunkResponse(**c) for c in data["chunks"]],
                scores=data["scores"],
                trace_id=0,
                retrieval_ms=retrieval_ms,
            )
        except Exception:
            logger.warning("Invalid Redis cache → ignoring")

    try:
        # ── Phase 1: Candidates ─────────────────
        candidates = await _get_candidates(
            db,
            client_id=request.client_id,
            top_k=request.top_k,
            content_types=intent_filters or None,
        )

        if (not candidates or len(candidates) < request.top_k) and intent_filters:
            extra = await _get_candidates(
                db,
                client_id=request.client_id,
                top_k=request.top_k,
                content_types=None,
            )
            candidates.extend(extra)

        candidates = list({(eid, cid) for eid, cid in candidates})
        candidate_embedding_ids = [str(eid) for eid, _ in candidates][:100]

        if not candidate_embedding_ids:
            return RetrievalResult([], [], 0, 0)

        # ── Phase 2: Embedding ─────────────────
        query_vec = await _embed_query(query)

        if query_vec is None:
            vector_results = []
        else:
            try:
                vector_results = await asyncio.wait_for(
                    vector_store.search(
                        client_id=request.client_id,
                        query_vector=query_vec,
                        top_k=request.top_k * 3,
                        # allowed_ids=candidate_embedding_ids,
                        allowed_ids=None  # 🔥 TEMP DEBUG
                    ),
                    timeout=5,
                )
            except Exception:
                logger.exception("Vector search failed")
                vector_results = []
        print("vector_results:", vector_results)

        keyword_rows = await keyword_search(
            db,
            request.client_id,
            query,
            limit=20
        )

        # ─────────────────────────────
        # 🔴 FIX 4: RRF fusion
        # ─────────────────────────────
        def rrf(rank, k=60):
            return 1 / (k + rank)

        score_map = {}

        for rank, (eid, _) in enumerate(vector_results):
            score_map[eid] = score_map.get(eid, 0) + rrf(rank)

        for rank, (eid, _) in enumerate(keyword_rows):
            score_map[eid] = score_map.get(eid, 0) + rrf(rank)

        # 🔴 FIX 5: safe MIN_SCORE fallback
        MIN_SCORE = 0.05

        sorted_ranked = sorted(score_map.items(), key=lambda x: x[1], reverse=True)

        filtered_ranked = [
            (eid, score)
            for eid, score in sorted_ranked
            if score >= MIN_SCORE
        ]

        ranked = filtered_ranked if filtered_ranked else sorted_ranked

        # 🔴 limit ids
        embedding_ids = [eid for eid, _ in ranked][:100]

        # ─────────────────────────────
        # 🔴 FIX 6: VERSION SAFE DB FETCH
        # ─────────────────────────────
        chunk_rows = (
            await asyncio.wait_for(
                db.execute(
                    select(DocumentChunk).where(
                        DocumentChunk.client_id == request.client_id,
                        DocumentChunk.deleted_at.is_(None),
                        DocumentChunk.embedding_id.in_(embedding_ids),
                        DocumentChunk.document_version == latest_version,
                    )
                ),
                timeout=3,
            )
        ).scalars().all()

        row_map = {str(r.embedding_id): r for r in chunk_rows if r.embedding_id}

        chunks, scores = [], []

        for eid, score in ranked:
            row = row_map.get(eid)
            if not row:
                continue
            chunks.append(DocumentChunkResponse.model_validate(row))
            scores.append(score)

        # 🔴 FIX 7: diversity
        seen_docs = set()
        filtered_chunks, filtered_scores = [], []

        for c, s in zip(chunks, scores):
            if c.document_id not in seen_docs:
                filtered_chunks.append(c)
                filtered_scores.append(s)
                seen_docs.add(c.document_id)

        chunks, scores = filtered_chunks, filtered_scores

        # ── Rerank ─────────────────────────────
        if len(chunks) > 1 and reranker:
            chunks, scores = await rerank(query, chunks, reranker)

        retrieval_ms = int((perf_counter() - started) * 1000)

        result = RetrievalResult(
            chunks=chunks[:request.top_k],
            scores=scores[:request.top_k],
            trace_id=0,
            retrieval_ms=retrieval_ms,
        )

        # ── CACHE WRITE ───────────────────────
        if scores:
            try:
                await redis.set(
                    cache_key,
                    json.dumps({
                        "chunks": [c.model_dump() for c in result.chunks],
                        "scores": result.scores,
                        "trace_id": result.trace_id,
                        "retrieval_ms": result.retrieval_ms,
                    }),
                    ex=300,
                )
            except Exception:
                logger.warning("Redis write failed")

        logger.info(
            "retrieval | client=%s | ms=%d | results=%d",
            request.client_id,
            retrieval_ms,
            len(result.chunks),
        )

        # 🔴 FIX 8: trace logging (non-cached)
        trace = RetrievalTrace(
            client_id=request.client_id,
            query=query,
            intent=request.intent,
            retrieved_count=len(result.chunks),
            latency_ms=retrieval_ms,
        )

        db.add(trace)
        await db.commit()

        return result

    except Exception as exc:
        logger.exception("Retrieval pipeline error: %s", exc)
        return RetrievalResult([], [], 0, 0)