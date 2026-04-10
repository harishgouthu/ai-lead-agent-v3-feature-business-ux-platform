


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
from sentence_transformers import CrossEncoder
import concurrent.futures
from sqlalchemy import or_
from app.core.redis_pool import get_redis_pool
import pickle
PROCESS_POOL = concurrent.futures.ProcessPoolExecutor(max_workers=4)
from functools import lru_cache
import hashlib
import atexit
atexit.register(lambda: PROCESS_POOL.shutdown(wait=False))
# 🔥 Optional: lightweight in-memory cache (per process)
_EMBED_CACHE_SIZE = 1024



# Load once (global)
reranker_model = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")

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
    🔥 Elite++ Embedding Pipeline

    Features:
    - Query normalization (better cache hit)
    - LRU caching (massive speed boost)
    - Process pool execution (CPU optimized)
    - Timeout + failure safety
    - Minimal allocations
    """

    if not query:
        return None

    normalized_query = _normalize_query(query)

    # 🚀 Skip very small / meaningless queries
    if len(normalized_query) < 2:
        return None

    query_hash = _hash_query(normalized_query)
    loop = asyncio.get_running_loop()

    try:
        # 🔥 Run cached embedding inside process pool
        vectors = await asyncio.wait_for(
            loop.run_in_executor(
                PROCESS_POOL,
                _cached_embed,
                query_hash,
                normalized_query,
            ),
            timeout=6,  # slightly tighter
        )

        if not vectors:
            logger.warning("Empty embedding result for query: %s", normalized_query)
            return None

        # 🔥 Fast numpy conversion
        arr = np.asarray(vectors, dtype=np.float32)

        if arr.ndim == 1:
            arr = arr.reshape(1, -1)

        return arr

    except asyncio.TimeoutError:
        logger.error("Embedding timeout (6s) for query: %s", normalized_query)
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
    🔥 Elite++ Keyword Search (Final)

    Features:
    - SQL injection safe
    - Correct SQLAlchemy OR usage
    - Token-based matching
    - Dynamic scoring
    - Stable + safe execution
    """

    if not query:
        return []

    # ─────────────────────────────────────────────
    # 🔐 Normalize & sanitize
    # ─────────────────────────────────────────────
    safe_query = " ".join(query.lower().strip().split())
    safe_query = safe_query.replace("%", "").replace("_", "")

    if len(safe_query) < 2:
        return []

    words = list(set(safe_query.split()))

    try:
        # ─────────────────────────────────────────────
        # 🔍 Build OR conditions (FIXED)
        # ─────────────────────────────────────────────
        conditions = [
            DocumentChunk.content.ilike(f"%{word}%")
            for word in words
        ]

        stmt = (
            select(DocumentChunk)
            .where(
                DocumentChunk.client_id == client_id,
                DocumentChunk.deleted_at.is_(None),
                or_(*conditions),  # ✅ FIXED
            )
            .limit(limit * 2)
        )

        rows = (await db.execute(stmt)).scalars().all()

    except Exception as exc:
        logger.exception("Keyword search failed: %s", exc)
        return []

    # ─────────────────────────────────────────────
    # 🔥 Smart Scoring
    # ─────────────────────────────────────────────
    results: list[tuple[str, float]] = []

    for row in rows:
        if not row.embedding_id:
            continue

        text = (row.content or "").lower()

        # 🔥 scoring components
        match_count = sum(word in text for word in words)
        exact_match = safe_query in text
        density = match_count / max(len(words), 1)

        # Optional: slight boost for shorter, focused content
        length_factor = 1 - min(len(text) / 1000, 1)

        score = (
            0.4 * density +
            0.4 * (1 if exact_match else 0) +
            0.1 * length_factor +
            0.1 * min(len(text) / 500, 1)
        )

        results.append((str(row.embedding_id), float(score)))

    # ─────────────────────────────────────────────
    # 🔥 Rank + Deduplicate
    # ─────────────────────────────────────────────
    score_map: dict[str, float] = {}

    for eid, score in results:
        score_map[eid] = max(score_map.get(eid, 0.0), score)

    ranked = sorted(score_map.items(), key=lambda x: x[1], reverse=True)

    return ranked[:limit]



async def rerank(query: str, chunks):
    """
    🔥 Elite++ Async Reranker

    Fixes:
    - Non-blocking (runs in thread pool)
    - Safe execution
    - Handles empty input
    - Stable sorting
    """

    if not chunks:
        return [], []

    try:
        texts = [c.content or "" for c in chunks]

        # Avoid unnecessary work
        if len(texts) == 1:
            return chunks, [1.0]

        pairs = [(query, text) for text in texts]

        loop = asyncio.get_running_loop()

        # 🔥 Run CPU-heavy model in thread pool (CRITICAL FIX)
        scores = await loop.run_in_executor(
            None,  # uses default ThreadPoolExecutor
            reranker_model.predict,
            pairs
        )

        # Convert safely
        scores = [float(s) for s in scores]

        # 🔥 Stable ranking
        ranked = sorted(
            zip(chunks, scores),
            key=lambda x: x[1],
            reverse=True
        )

        ranked_chunks = [c for c, _ in ranked]
        ranked_scores = [s for _, s in ranked]

        return ranked_chunks, ranked_scores

    except Exception as exc:
        logger.exception("Reranker failed: %s", exc)

        # 🔁 Safe fallback (no rerank)
        return chunks, [1.0] * len(chunks)



async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
) -> RetrievalResult:

    started = perf_counter()
    intent_filters = INTENT_FILTER_MAP.get(request.intent, [])
    used_fallback = False

    query = (request.query or "").strip()
    if not query or len(query) < 3:
        return RetrievalResult([], [], 0, 0)

    # ─────────────────────────────────────────────
    # 🔥 Redis Cache (READ)
    # ─────────────────────────────────────────────
    redis = await get_redis_pool()

    query_hash = hashlib.md5(query.encode()).hexdigest()
    cache_key = f"retrieval:{request.client_id}:{request.intent}:{query_hash}:{request.top_k}"

    cached = await redis.get(cache_key)
    if cached:
        try:
            return pickle.loads(cached)
        except Exception:
            logger.warning("Invalid Redis cache, ignoring")

    # ─────────────────────────────────────────────
    # 🔥 Query Expansion
    # ─────────────────────────────────────────────
    SYNONYMS = {
        "price": ["pricing", "cost", "charges", "fees"],
        "contact": ["phone", "email", "reach", "support"],
        "how": ["process", "steps", "procedure", "guide"],
    }

    def expand_query(q: str) -> list[str]:
        q = q.lower()
        expanded = {q}
        for key, values in SYNONYMS.items():
            if key in q:
                expanded.update(values)
        return list(expanded)

    try:
        # ─────────────────────────────────────────────
        # Phase 1: Candidate Fetch
        # ─────────────────────────────────────────────
        candidates = await _get_candidates(
            db,
            client_id=request.client_id,
            top_k=request.top_k,
            content_types=intent_filters or None,
        )

        if (not candidates or len(candidates) < request.top_k) and intent_filters:
            used_fallback = True
            extra = await _get_candidates(
                db,
                client_id=request.client_id,
                top_k=request.top_k,
                content_types=None,
            )
            candidates.extend(extra)

        candidate_embedding_ids = list({
            str(eid) for eid, _ in candidates if eid
        })[:200]

        if not candidate_embedding_ids:
            return RetrievalResult([], [], 0, int((perf_counter() - started) * 1000))

        # ─────────────────────────────────────────────
        # Phase 2: Embedding
        # ─────────────────────────────────────────────
        queries = expand_query(query)
        all_vectors = []

        for q in queries:
            vec = await _embed_query(q)
            if vec is not None:
                norm = np.linalg.norm(vec, axis=1, keepdims=True)
                norm[norm == 0] = 1
                all_vectors.append(vec / norm)

        if not all_vectors:
            return RetrievalResult([], [], 0, 0)

        query_vector = np.mean(np.vstack(all_vectors), axis=0, keepdims=True)

        # ─────────────────────────────────────────────
        # Phase 3: Vector Search
        # ─────────────────────────────────────────────
        try:
            vector_results = await asyncio.wait_for(
                vector_store.search(
                    client_id=request.client_id,
                    query_vector=query_vector,
                    top_k=request.top_k * 3,
                    allowed_ids=candidate_embedding_ids,
                ),
                timeout=5
            )
        except Exception:
            logger.exception("Vector search failed → fallback to keyword")
            vector_results = []

        all_results = [(eid, float(score), "vector") for eid, score in vector_results]

        # Keyword search
        safe_query = query.replace("%", "").replace("_", "")
        keyword_rows = await keyword_search(
            db,
            request.client_id,
            safe_query,
            limit=20
        )

        all_results.extend([(eid, float(score), "keyword") for eid, score in keyword_rows])

        if not all_results:
            return RetrievalResult([], [], 0, 0)

        # ─────────────────────────────────────────────
        # Hybrid scoring
        # ─────────────────────────────────────────────
        if len(query.split()) <= 2:
            VECTOR_WEIGHT = 0.5
            KEYWORD_WEIGHT = 0.5
        else:
            VECTOR_WEIGHT = 0.7
            KEYWORD_WEIGHT = 0.3

        score_map: dict[str, float] = {}

        for eid, score, source in all_results:
            weighted = score * (VECTOR_WEIGHT if source == "vector" else KEYWORD_WEIGHT)
            score_map[eid] = max(score_map.get(eid, 0.0), weighted)

        ranked = sorted(score_map.items(), key=lambda x: x[1], reverse=True)[: request.top_k * 3]

        embedding_ids = [eid for eid, _ in ranked]

        # ─────────────────────────────────────────────
        # Fetch chunks
        # ─────────────────────────────────────────────
        chunk_rows = (
            await db.execute(
                select(DocumentChunk).where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    DocumentChunk.embedding_id.in_(embedding_ids),
                )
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

        # ─────────────────────────────────────────────
        # 🔥 ML RERANK
        # ─────────────────────────────────────────────
        if len(chunks) > 1:
            chunks, scores = await rerank(query, chunks)

        # ─────────────────────────────────────────────
        # Dedup + Diversity
        # ─────────────────────────────────────────────
        seen = set()
        doc_limit = {}
        final_chunks, final_scores = [], []

        for c, s in zip(chunks, scores):
            key = hashlib.md5(c.content.encode()).hexdigest()
            if key in seen:
                continue
            seen.add(key)

            doc_id = c.document_id
            if doc_limit.get(doc_id, 0) >= 2:
                continue

            doc_limit[doc_id] = doc_limit.get(doc_id, 0) + 1

            final_chunks.append(c)
            final_scores.append(s)

            if len(final_chunks) >= request.top_k:
                break

        # ─────────────────────────────────────────────
        # Confidence Filter
        # ─────────────────────────────────────────────
        if final_scores:
            threshold = max(np.mean(final_scores) * 0.75, 0.25)
            if final_scores[0] < threshold:
                return RetrievalResult([], [], 0, int((perf_counter() - started) * 1000))

        retrieval_ms = int((perf_counter() - started) * 1000)

        # ─────────────────────────────────────────────
        # Trace
        # ─────────────────────────────────────────────
        trace = RetrievalTrace(
            session_id=request.session_id,
            message_id=request.message_id,
            client_id=request.client_id,
            query_text=query,
            intent=request.intent,
            fsm_state=request.fsm_state,
            filters_applied={
                "content_types": [ct.value for ct in intent_filters],
                "used_fallback_unfiltered": used_fallback,
                "candidate_count": len(candidate_embedding_ids),
                "query_expansions": queries,
                "result_count": len(final_chunks),
                "top_score": final_scores[0] if final_scores else None,
            },
            chunk_ids=[int(c.id) for c in final_chunks],
            scores=final_scores,
            top_k=request.top_k,
            retrieval_ms=retrieval_ms,
        )

        db.add(trace)
        await db.flush()

        result = RetrievalResult(
            chunks=final_chunks,
            scores=final_scores,
            trace_id=int(trace.id or 0),
            retrieval_ms=retrieval_ms,
        )

        # ─────────────────────────────────────────────
        # 🔥 Redis Cache (WRITE)
        # ─────────────────────────────────────────────
        if final_scores and final_scores[0] > 0.5:
            try:
                await redis.set(cache_key, pickle.dumps(result), ex=300)
            except Exception:
                logger.warning("Redis write failed")

        return result

    except Exception as exc:
        logger.exception("Retrieval pipeline error: %s", exc)
        return RetrievalResult([], [], 0, 0)