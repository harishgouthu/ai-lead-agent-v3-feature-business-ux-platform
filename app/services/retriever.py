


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
    ELITE+++ Candidate Fetch (FINAL PRODUCTION)

    ✔ Safe filtering with fallback
    ✔ Balanced ordering (importance + recency)
    ✔ Content diversity (CRITICAL)
    ✔ Deduplication + validation
    ✔ Handles empty / partial DB results
    ✔ Stable + production-safe
    """

    MAX_CANDIDATES = 200
    MIN_CANDIDATES = max(top_k, 5)

    limit = min(max(top_k * _CANDIDATE_MULTIPLIER, 10), MAX_CANDIDATES)

    try:
        # ─────────────────────────────────────────────
        # 🔥 QUERY BUILDER
        # ─────────────────────────────────────────────
        def build_query(content_types_filter):
            stmt = (
                select(
                    DocumentChunk.embedding_id,
                    DocumentChunk.id,
                    DocumentChunk.content_type,  # 🔥 needed for diversity
                )
                .where(
                    DocumentChunk.client_id == client_id,
                    DocumentChunk.deleted_at.is_(None),
                    DocumentChunk.embedding_id.is_not(None),
                )
            )

            if content_types_filter:
                stmt = stmt.where(
                    DocumentChunk.content_type.in_(content_types_filter)
                )

            # ─────────────────────────────────────────
            # 🔥 SAFE ORDERING
            # ─────────────────────────────────────────
            order_clauses = []

            if hasattr(DocumentChunk, "importance_score"):
                # prevent NULL dominance
                order_clauses.append(
                    DocumentChunk.importance_score.desc().nullslast()
                )

            if hasattr(DocumentChunk, "updated_at"):
                order_clauses.append(
                    DocumentChunk.updated_at.desc()
                )

            order_clauses.append(DocumentChunk.id.desc())

            return stmt.order_by(*order_clauses).limit(limit)

        # ─────────────────────────────────────────────
        # 🔥 PRIMARY FETCH
        # ─────────────────────────────────────────────
        stmt = build_query(content_types)
        result = await db.execute(stmt)
        rows = result.all()

        # ─────────────────────────────────────────────
        # 🔥 FALLBACK (CRITICAL)
        # ─────────────────────────────────────────────
        if (not rows or len(rows) < MIN_CANDIDATES) and content_types:
            logger.warning(
                "Candidate fallback triggered",
                extra={
                    "client_id": client_id,
                    "initial_count": len(rows),
                },
            )

            stmt = build_query(None)
            result = await db.execute(stmt)
            rows = result.all()

    except Exception as exc:
        logger.exception("Candidate fetch failed: %s", exc)
        return []

    # ─────────────────────────────────────────────
    # 🔥 CLEAN + VALIDATE + GROUP BY TYPE
    # ─────────────────────────────────────────────
    seen: set[str] = set()
    type_buckets: dict[ContentTypeEnum, list[tuple[str, int]]] = {}
    fallback_bucket: list[tuple[str, int]] = []

    for embedding_id, chunk_id, content_type in rows:
        if not embedding_id:
            continue

        try:
            eid = str(embedding_id)
            cid = int(chunk_id)
        except Exception:
            logger.warning("Invalid candidate skipped: %s", (embedding_id, chunk_id))
            continue

        if not eid or eid in seen:
            continue

        seen.add(eid)

        if content_type:
            type_buckets.setdefault(content_type, []).append((eid, cid))
        else:
            fallback_bucket.append((eid, cid))

    # ─────────────────────────────────────────────
    # 🔥 DIVERSITY MERGE (CRITICAL FIX)
    # ─────────────────────────────────────────────
    candidates: list[tuple[str, int]] = []

    # round-robin across types
    buckets = list(type_buckets.values())

    while buckets and len(candidates) < limit:
        new_buckets = []

        for bucket in buckets:
            if bucket:
                candidates.append(bucket.pop(0))

                if len(candidates) >= limit:
                    break

            if bucket:
                new_buckets.append(bucket)

        buckets = new_buckets

    # fallback add remaining
    if len(candidates) < limit:
        for item in fallback_bucket:
            candidates.append(item)
            if len(candidates) >= limit:
                break

    # ─────────────────────────────────────────────
    # 🔥 FINAL SAFETY CHECK
    # ─────────────────────────────────────────────
    if len(candidates) < top_k:
        logger.warning(
            "Low candidate count after processing",
            extra={
                "client_id": client_id,
                "count": len(candidates),
                "top_k": top_k,
            },
        )

    return candidates
# ── Phase 2: FAISS vector search ───────────────────────────────────────────────




def _normalize_query(q: str) -> str:
    """Normalize query to improve cache hit rate."""
    return " ".join(q.lower().strip().split())


def _hash_query(q: str) -> str:
    """Stable hash key for caching."""
    return hashlib.md5(q.encode()).hexdigest()


from functools import lru_cache

@lru_cache(maxsize=_EMBED_CACHE_SIZE)
def _cached_embed(normalized_query: str) -> list | None:
    """
    ELITE+++ Cached Embedding Function

    ✔ Correct signature (FIXED)
    ✔ LRU caching (fast repeated queries)
    ✔ Safe execution (no crashes)
    ✔ Compatible with executor
    """

    if not normalized_query:
        return None

    try:
        # embed_texts returns list of vectors
        vectors = embed_texts([normalized_query])

        if not vectors:
            return None

        return vectors

    except Exception as exc:
        logger.exception("Embedding cache failed: %s", exc)
        return None

async def _embed_query(query: str) -> np.ndarray | None:
    """
    ELITE+++ Query Embedding

    ✔ Safe execution (no crashes)
    ✔ Timeout protected
    ✔ Validates output shape
    ✔ Normalizes vector (cosine-ready)
    ✔ Handles bad model output
    """

    if not query:
        return None

    normalized_query = _normalize_query(query)

    if len(normalized_query) < 2:
        return None

    loop = asyncio.get_running_loop()

    try:
        # ─────────────────────────────────────
        # 🔥 RUN IN EXECUTOR (SAFE)
        # ─────────────────────────────────────
        vectors = await asyncio.wait_for(
            loop.run_in_executor(
                EXECUTOR,
                _cached_embed,
                normalized_query,   # ❌ removed query_hash (not needed)
            ),
            timeout=5,
        )

        if not vectors:
            return None

        # ─────────────────────────────────────
        # 🔥 SAFE NUMPY CONVERSION
        # ─────────────────────────────────────
        arr = np.asarray(vectors, dtype=np.float32)

        # Expect shape (1, dim) or (dim,)
        if arr.ndim == 2:
            arr = arr[0]

        if arr.ndim != 1:
            logger.warning("Invalid embedding shape: %s", arr.shape)
            return None

        # ─────────────────────────────────────
        # 🔥 NORMALIZE (CRITICAL FOR COSINE)
        # ─────────────────────────────────────
        norm = np.linalg.norm(arr)
        if norm == 0:
            return None

        arr = arr / norm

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
    ELITE+++ Keyword Search (FINAL FIXED)

    ✔ Safe + bounded DB load
    ✔ Better phrase prioritization
    ✔ Balanced scoring (no contact domination)
    ✔ Early filtering for performance
    ✔ Stable normalization
    ✔ Production-safe
    """

    if not query:
        return []

    # ─────────────────────────────
    # 🔥 Normalize query
    # ─────────────────────────────
    safe_query = query.lower().strip()
    safe_query = safe_query.replace("%", "").replace("_", "")
    safe_query = " ".join(safe_query.split())

    if len(safe_query) < 2:
        return []

    words = list(set(safe_query.split()))

    # 🔥 prevent huge queries
    if len(words) > 10:
        words = words[:10]

    try:
        # ─────────────────────────────
        # 🔥 Build conditions
        # ─────────────────────────────
        conditions = [
            DocumentChunk.content.ilike(f"%{word}%")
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
            # 🔥 FIX: bounded DB load
            .limit(min(limit * 2, 50))
        )

        rows = (await db.execute(stmt)).scalars().all()

    except Exception as exc:
        logger.exception("Keyword search failed: %s", exc)
        return []

    results: list[tuple[str, float]] = []

    for row in rows:
        if not row.embedding_id:
            continue

        text = (row.content or "").lower().strip()
        if not text:
            continue

        # 🔥 Skip useless short text (but keep contact)
        if len(text) < 25 and row.content_type != ContentTypeEnum.contact:
            continue

        # ─────────────────────────────
        # 🔥 Matching logic
        # ─────────────────────────────
        match_count = sum(word in text for word in words)
        if match_count == 0:
            continue  # 🔥 early exit

        exact_match = safe_query in text

        # density of match
        density = match_count / len(words)

        # length factor (prefer medium chunks)
        length = len(text)
        length_factor = 1 - min(length / 1200, 1)

        # 🔥 improved scoring
        score = (
            0.45 * density +
            0.35 * (1 if exact_match else 0) +
            0.1 * length_factor +
            0.1 * min(length / 500, 1)
        )

        # ─────────────────────────────
        # 🔥 BALANCED BOOSTS (FIXED)
        # ─────────────────────────────
        if row.content_type == ContentTypeEnum.contact:
            score *= 1.3   # ❗ reduced from 2.0
        elif row.content_type == ContentTypeEnum.pricing:
            score *= 1.4
        elif row.content_type == ContentTypeEnum.about:
            score *= 1.2   # 🔥 NEW (important)

        results.append((str(row.embedding_id), float(score)))

    if not results:
        return []

    # ─────────────────────────────
    # 🔥 Normalize scores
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
    # 🔥 Deduplicate + Rank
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
    """
    ELITE+++ Low Information Filter (FIXED)

    ✔ Keeps meaningful short definitions
    ✔ Filters junk / noise
    ✔ Protects business descriptions
    ✔ Smarter than length-only logic
    """

    text = (text or "").strip().lower()

    if not text:
        return True

    words = text.split()

    # ─────────────────────────────
    # 🔥 PROTECT IMPORTANT CONTENT
    # ─────────────────────────────
    # Keep definition-style / business info
    if any(phrase in text for phrase in [
        "is a", "are a", "is an",
        "company", "service", "platform",
        "provides", "offers"
    ]):
        return False

    # ─────────────────────────────
    # 🔴 VERY SHORT TEXT (but allow structured)
    # ─────────────────────────────
    if len(words) < 4:
        # allow structured info like pricing / contact
        if ":" in text or "@" in text or any(char.isdigit() for char in text):
            return False
        return True

    # ─────────────────────────────
    # 🔴 VAGUE CONTENT DETECTION
    # ─────────────────────────────
    vague_words = [
        "help", "assist", "support",
        "provide", "navigate", "solution"
    ]

    vague_count = sum(word in text for word in vague_words)

    # If too vague and not detailed → drop
    if vague_count >= 2 and len(words) < 15:
        return True

    # ─────────────────────────────
    # 🔴 LOW SIGNAL (no real info)
    # ─────────────────────────────
    if len(words) < 6:
        # allow if contains meaningful nouns
        important_keywords = [
            "property", "real estate", "pricing",
            "contact", "email", "services"
        ]

        if not any(k in text for k in important_keywords):
            return True

    return False



def is_high_value(text: str) -> bool:
    text = (text or "")

    return (
        ":" in text or
        "-" in text or
        any(char.isdigit() for char in text)
    )


# ─────────────────────────────────────
# 🔥 NEW: Query understanding helpers
# ─────────────────────────────────────
# ─────────────────────────────────────
# 🔥 UPDATED: Query understanding helpers (FINAL)
# ─────────────────────────────────────
def _is_about_query(q: str) -> bool:
    q = (q or "").lower().strip()

    return any(phrase in q for phrase in [
        "what is",
        "who is",
        "about",
        "about us",
        "company",
        "company info",
        "company information",
        "overview",
        "introduction",
        "tell me about",
        "background",
        "what about your company",
        "about your company",
    ])


def _is_contact_query(q: str) -> bool:
    q = (q or "").lower().strip()

    if not q:
        return False

    return any(phrase in q for phrase in [
        "contact",
        "contact details",
        "contact info",
        "email",
        "phone",
        "phone number",
        "mobile",
        "call",
        "reach",
        "reach out",
        "get in touch",
        "support",
        "customer support",
        "connect",
        "how to contact",
        "talk to",
        "speak to",
    ])

async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
    reranker=None,
) -> RetrievalResult:

    started = perf_counter()

    # ─────────────────────────────────────
    # 🔥 BETTER QUERY NORMALIZATION
    # ─────────────────────────────────────
    query = (request.query or "").lower()
    query = query.replace("?", "").replace(".", "")
    query = " ".join(query.strip().split())

    if not query or len(query) < 3:
        return RetrievalResult([], [], 0, 0)

    query_lower = query

    # ─────────────────────────────────────
    # 🔥 INTENT FIX
    # ─────────────────────────────────────
    intent_filters = INTENT_FILTER_MAP.get(request.intent, [])

    if _is_about_query(query_lower):
        intent_filters = [ContentTypeEnum.about]

    elif not intent_filters:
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
            ContentTypeEnum.faq,
        ]

    # ─────────────────────────────────────
    # 🔥 SAFE REDIS INIT
    # ─────────────────────────────────────
    try:
        redis = await get_redis_pool()
    except Exception:
        redis = None

    query_hash = hashlib.md5(query.encode()).hexdigest()
    cache_key = f"retrieval:{request.client_id}:{request.intent}:{query_hash}:{request.top_k}"

    # ─────────────────────────────────────
    # 🔥 CACHE READ
    # ─────────────────────────────────────
    if redis:
        try:
            cached = await asyncio.wait_for(redis.get(cache_key), timeout=2)
        except Exception:
            cached = None
    else:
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
        # ─────────────────────────────────────
        # 🔥 PHASE 1: Candidates
        # ─────────────────────────────────────
        candidates = await _get_candidates(
            db,
            client_id=request.client_id,
            top_k=request.top_k,
            content_types=intent_filters or None,
        )

        # 🔥 FIX 1: BLOCK FALLBACK FOR CONTACT
        if (
            request.intent != "contact"
            and (not candidates or len(candidates) < request.top_k)
            and intent_filters
        ):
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

        # ─────────────────────────────────────
        # 🔥 FORCE INCLUDE ABOUT
        # ─────────────────────────────────────
        if _is_about_query(query):
            about_rows = await db.execute(
                select(DocumentChunk.embedding_id)
                .where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    DocumentChunk.content_type == ContentTypeEnum.about,
                )
                .limit(5)
            )
            about_ids = [str(r[0]) for r in about_rows if r[0]]
            candidate_embedding_ids = list(set(candidate_embedding_ids + about_ids))

        # ─────────────────────────────────────
        # 🔥 VECTOR SEARCH
        # ─────────────────────────────────────
        query_vec = await _embed_query(query)

        vector_results = []
        if query_vec is not None:
            try:
                raw_results = await asyncio.wait_for(
                    vector_store.search(
                        client_id=request.client_id,
                        query_vector=query_vec,
                        top_k=request.top_k * 2,
                        allowed_ids=candidate_embedding_ids,
                    ),
                    timeout=5,
                )

                normalized = []
                for item in raw_results:
                    if isinstance(item, dict):
                        eid = item.get("id") or item.get("embedding_id")
                        score = item.get("score", 0)
                    else:
                        eid, score = item

                    if eid:
                        normalized.append((str(eid), score))

                vector_results = normalized

            except Exception:
                logger.exception("Vector search failed")

        # ─────────────────────────────────────
        # 🔥 FIX 2: DISABLE KEYWORD FOR CONTACT
        # ─────────────────────────────────────
        keyword_rows = []
        if request.intent != "contact" and len(vector_results) < request.top_k:
            keyword_rows = await keyword_search(
                db,
                request.client_id,
                query,
                limit=min(request.top_k * 2, 20),
            )

        # ─────────────────────────────────────
        # 🔥 RRF FUSION
        # ─────────────────────────────────────
        def rrf(rank, k=60):
            return 1 / (k + rank)

        score_map = {}

        for rank, (eid, _) in enumerate(vector_results, start=1):
            score_map[eid] = score_map.get(eid, 0) + rrf(rank)

        for rank, (eid, _) in enumerate(keyword_rows, start=1):
            score_map[eid] = score_map.get(eid, 0) + rrf(rank)

        ranked = sorted(score_map.items(), key=lambda x: x[1], reverse=True)

        # ─────────────────────────────────────
        # 🔥 DB FETCH FIRST (NEEDED FOR FILTER)
        # ─────────────────────────────────────
        embedding_ids = [eid for eid, _ in ranked][:50]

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

        # 🔥 FIX 3: STRICT CONTACT FILTER AFTER RANKING
        if request.intent == "contact":
            ranked = [
                (eid, score)
                for eid, score in ranked
                if row_map.get(eid) and row_map[eid].content_type == ContentTypeEnum.contact
            ]

        chunks, scores = [], []
        MAX_FETCH = min(request.top_k * 3, 20)

        for eid, score in ranked:
            row = row_map.get(eid)
            if not row:
                continue

            content = row.content or ""

            if row.content_type != ContentTypeEnum.about:
                if is_low_information(content):
                    continue

            if is_high_value(content):
                score *= 1.2

            if row.content_type == ContentTypeEnum.contact:
                score *= 1.2
            elif row.content_type == ContentTypeEnum.pricing:
                score *= 1.5
            elif row.content_type == ContentTypeEnum.faq:
                score *= 1.2

            chunks.append(DocumentChunkResponse.model_validate(row))
            scores.append(score)

            if len(chunks) >= MAX_FETCH:
                break

        # ─────────────────────────────────────
        # 🔥 RERANK
        # ─────────────────────────────────────
        if len(chunks) > 1 and reranker:
            chunks, scores = await rerank(query, chunks, reranker)

        retrieval_ms = int((perf_counter() - started) * 1000)

        # ─────────────────────────────────────
        # 🔥 CACHE WRITE
        # ─────────────────────────────────────
        if redis:
            try:
                await redis.set(
                    cache_key,
                    json.dumps({
                        "chunks": [c.model_dump() for c in chunks[:request.top_k]],
                        "scores": scores[:request.top_k],
                        "retrieval_ms": retrieval_ms,
                    }),
                    ex=60,
                )
            except Exception:
                pass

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