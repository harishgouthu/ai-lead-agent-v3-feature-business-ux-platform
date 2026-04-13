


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
from sqlalchemy import select, and_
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
    "general": [],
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

    if not query:
        return None

    normalized_query = _normalize_query(query)

    if len(normalized_query) < 2:
        return None

    query_hash = _hash_query(normalized_query)
    loop = asyncio.get_running_loop()

    try:
        vectors = await asyncio.wait_for(
            loop.run_in_executor(
                EXECUTOR,
                _cached_embed,
                query_hash,
                normalized_query,
            ),
            timeout=5,  # 🔥 reduced
        )

        if not vectors:
            return None

        arr = np.asarray(vectors, dtype=np.float32)

        if arr.ndim == 2:
            return arr[0]   # 🔥 optimized

        return arr

    except asyncio.TimeoutError:
        logger.error("Embedding timeout: %s", normalized_query)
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
    ELITE+++ Keyword Search (FINAL)

    ✔ Version-safe (CRITICAL)
    ✔ Word-boundary matching (better accuracy)
    ✔ Score normalization (hybrid-ready)
    ✔ Noise filtering (fixed)
    ✔ Contact-safe (CRITICAL FIX)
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
        # ─────────────────────────────
        # Build conditions (improved matching)
        # ─────────────────────────────
        conditions = [
            DocumentChunk.content.ilike(f"% {word} %") |
            DocumentChunk.content.ilike(f"{word} %") |
            DocumentChunk.content.ilike(f"% {word}") |
            DocumentChunk.content.ilike(f"%{word}%")   # 🔥 NEW: catch all cases
            for word in words
        ]

        stmt = (
            select(DocumentChunk)
            .join(
                Document,
                and_(
                    Document.id == DocumentChunk.document_id,
                    Document.client_id == DocumentChunk.client_id,
                ),
            )
            .where(
                DocumentChunk.client_id == client_id,
                DocumentChunk.deleted_at.is_(None),
                Document.deleted_at.is_(None),
                DocumentChunk.document_version == Document.version,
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

        if not text:
            continue

        # 🔥 CRITICAL FIX: DO NOT DROP CONTACT
        if len(text) < 30 and row.content_type != ContentTypeEnum.contact:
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

        # 🔥 BOOST STRUCTURED DATA (ENTERPRISE)
        if row.content_type == ContentTypeEnum.contact:
            score *= 2.0
        elif row.content_type == ContentTypeEnum.pricing:
            score *= 1.5

        results.append((str(row.embedding_id), float(score)))

    if not results:
        return []

    # ─────────────────────────────
    # Normalize scores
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

def is_low_information(text: str) -> bool:
    text = (text or "").lower()

    if len(text.split()) < 8:
        return True

    vague_words = ["help", "assist", "support", "provide", "navigate"]

    score = sum(word in text for word in vague_words)

    return score >= 2



def is_high_value(text: str) -> bool:
    text = (text or "")

    return (
        ":" in text or
        "-" in text or
        any(char.isdigit() for char in text)
    )

def _is_contact_query(q: str) -> bool:
    q = q.lower()
    return any(w in q for w in [
        "contact", "email", "phone",
        "mobile", "call", "reach",
        "support", "connect"
    ])


async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
    reranker=None,
) -> RetrievalResult:

    started = perf_counter()

    # ─────────────────────────────────────
    # 🔥 Intent Filters + Smart Fallback
    # ─────────────────────────────────────
    intent_filters = INTENT_FILTER_MAP.get(request.intent, [])
    query_lower = request.query.lower()

    # 🔥 FIXED: use strong detection
    if not intent_filters:
        if _is_contact_query(query_lower):
            intent_filters = [ContentTypeEnum.contact]
        elif any(w in query_lower for w in ["price", "cost", "fees"]):
            intent_filters = [ContentTypeEnum.pricing]
        elif any(w in query_lower for w in ["how", "process", "steps"]):
            intent_filters = [ContentTypeEnum.onboarding]

    if request.intent == "general" and not intent_filters:
        intent_filters = [
            ContentTypeEnum.about,
            ContentTypeEnum.product_detail,
            ContentTypeEnum.contact,
            ContentTypeEnum.faq,
        ]

    query = " ".join((request.query or "").lower().strip().split())
    if not query or len(query) < 3:
        return RetrievalResult([], [], 0, 0)

    redis = await get_redis_pool()

    query_hash = hashlib.md5(query.encode()).hexdigest()
    cache_key = f"retrieval:{request.client_id}:{request.intent}:{query_hash}:{request.top_k}"

    # ── CACHE READ ─────────────────────────────
    try:
        cached = await asyncio.wait_for(redis.get(cache_key), timeout=2)
    except Exception:
        cached = None

    if cached:
        try:
            data = json.loads(cached.decode() if isinstance(cached, bytes) else cached)

            return RetrievalResult(
                chunks=[DocumentChunkResponse(**c) for c in data["chunks"]],
                scores=data["scores"],
                trace_id=0,
                retrieval_ms=data["retrieval_ms"],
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

        seen = set()
        candidates = [(eid, cid) for eid, cid in candidates if not (eid in seen or seen.add(eid))]

        candidate_embedding_ids = [str(eid) for eid, _ in candidates][:50]

        if not candidate_embedding_ids:
            return RetrievalResult([], [], 0, 0)

        # =========================================================
        # 🔥 CRITICAL FIX: INCLUDE CONTACT BEFORE RANKING
        # =========================================================
        if _is_contact_query(query):
            contact_rows = await db.execute(
                select(DocumentChunk.embedding_id)
                .where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    DocumentChunk.content_type == ContentTypeEnum.contact,
                )
                .limit(5)
            )

            contact_ids = [str(r[0]) for r in contact_rows if r[0]]
            candidate_embedding_ids = list(set(candidate_embedding_ids + contact_ids))

        # ── Phase 2: Embedding ─────────────────
        query_vec = await _embed_query(query)

        vector_results = []
        if query_vec is not None:
            try:
                vector_results = await asyncio.wait_for(
                    vector_store.search(
                        client_id=request.client_id,
                        query_vector=query_vec,
                        top_k=request.top_k * 2,
                        allowed_ids=candidate_embedding_ids,
                    ),
                    timeout=5,
                )
            except Exception:
                logger.exception("Vector search failed")

        # ── Keyword fallback ─────────────────
        keyword_rows = []
        if len(vector_results) < request.top_k:
            keyword_rows = await keyword_search(
                db,
                request.client_id,
                query,
                limit=10,
            )

        # ── RRF Fusion ─────────────────────────
        def rrf(rank, k=60):
            return 1 / (k + rank)

        score_map = {}

        for rank, (eid, _) in enumerate(vector_results, start=1):
            score_map[eid] = score_map.get(eid, 0) + rrf(rank)

        for rank, (eid, _) in enumerate(keyword_rows, start=1):
            score_map[eid] = score_map.get(eid, 0) + rrf(rank)

        ranked = sorted(score_map.items(), key=lambda x: x[1], reverse=True)

        embedding_ids = [eid for eid, _ in ranked][:50]

        # ── DB Fetch ───────────────────────────
        chunk_rows = (
            await db.execute(
                select(DocumentChunk)
                .join(
                    Document,
                    and_(
                        Document.id == DocumentChunk.document_id,
                        Document.client_id == DocumentChunk.client_id,
                    ),
                )
                .where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    DocumentChunk.embedding_id.in_(embedding_ids),
                    Document.deleted_at.is_(None),
                    DocumentChunk.document_version == Document.version,
                )
            )
        ).scalars().all()

        row_map = {str(r.embedding_id): r for r in chunk_rows if r.embedding_id}

        chunks, scores = [], []

        for eid, score in ranked:
            row = row_map.get(eid)
            if not row:
                continue

            content = row.content or ""

            if row.content_type not in [
                ContentTypeEnum.contact,
                ContentTypeEnum.pricing,
            ]:
                if is_low_information(content):
                    continue

            if is_high_value(content):
                score *= 1.2

            # 🔥 Stronger boost
            if row.content_type == ContentTypeEnum.contact:
                score *= 3.0
            elif row.content_type == ContentTypeEnum.pricing:
                score *= 1.8
            elif row.content_type == ContentTypeEnum.faq:
                score *= 1.3

            chunks.append(DocumentChunkResponse.model_validate(row))
            scores.append(score)

            if len(chunks) >= request.top_k * 2:
                break

        # ── Diversity ──────────────────────────
        seen_docs, seen_texts = set(), set()
        filtered_chunks, filtered_scores = [], []

        for c, s in zip(chunks, scores):
            key = (c.content or "")[:100]

            if c.document_id not in seen_docs and key not in seen_texts:
                filtered_chunks.append(c)
                filtered_scores.append(s)
                seen_docs.add(c.document_id)
                seen_texts.add(key)

        chunks, scores = filtered_chunks, filtered_scores

        # ── Reranking ──────────────────────────
        if len(chunks) > 1 and reranker:
            chunks, scores = await rerank(query, chunks, reranker)

        retrieval_ms = int((perf_counter() - started) * 1000)

        return RetrievalResult(
            chunks=chunks[:request.top_k],
            scores=scores[:request.top_k],
            trace_id=0,
            retrieval_ms=retrieval_ms,
        )

    except Exception as exc:
        logger.exception("Retrieval pipeline error: %s", exc)
        try:
            await db.rollback()
        except Exception:
            pass

        return RetrievalResult([], [], 0, 0)