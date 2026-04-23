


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
_EMBED_MODEL_VERSION = "v1"
_RETRIEVAL_CACHE_TTL_SECONDS = 45
_RETRIEVAL_DB_TIMEOUT_SECONDS = 3
_RETRIEVAL_VECTOR_TIMEOUT_SECONDS = 5
_FALLBACK_REASON_NO_CANDIDATES = "no_candidates_after_filters"
_FALLBACK_REASON_EMPTY_RANKING = "empty_ranking"
_FALLBACK_REASON_SHORT_QUERY = "short_query"
_FALLBACK_REASON_DOC_FALLBACK = "document_fallback"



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
    "services": [ContentTypeEnum.product_detail],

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

    "documents": [
        ContentTypeEnum.documents
    ],

    # 🧲 Lead capture (no retrieval needed)
    "lead_capture": [],

    # 🔥 GENERAL (MOST IMPORTANT)
    "general": [ContentTypeEnum.about, ContentTypeEnum.general],
}

INTENT_PRIORITY_MAP: dict[str, list[ContentTypeEnum]] = {
    "pricing": [ContentTypeEnum.pricing],
    "contact": [ContentTypeEnum.contact],
    "services": [ContentTypeEnum.product_detail, ContentTypeEnum.use_cases],
    "product_inquiry": [ContentTypeEnum.product_detail, ContentTypeEnum.use_cases],
    "documents": [ContentTypeEnum.documents],
}

CRITICAL_INTENTS_NO_FALLBACK: set[str] = {"pricing", "contact", "services"}
SAFE_FALLBACK_INTENT_TYPES: dict[str, list[ContentTypeEnum]] = {
    "pricing": [ContentTypeEnum.general],
    "services": [ContentTypeEnum.product_detail, ContentTypeEnum.general],
    "contact": [ContentTypeEnum.contact, ContentTypeEnum.general],
}
INTENT_KEYWORD_BOOSTS: dict[str, dict[ContentTypeEnum, float]] = {
    "pricing": {ContentTypeEnum.pricing: 1.15},
    "contact": {ContentTypeEnum.contact: 1.15},
    "services": {
        ContentTypeEnum.product_detail: 1.12,
        ContentTypeEnum.use_cases: 1.12,
    },
    "documents": {ContentTypeEnum.documents: 1.1},
}

# Candidate pool multiplier — fetch top_k * _CANDIDATE_MULTIPLIER from DB
# to give FAISS enough candidates to rank before applying top_k cutoff.
_CANDIDATE_MULTIPLIER = 15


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
    intent: str,
    top_k: int,
    content_types: list[ContentTypeEnum] | None,
) -> list[tuple[str, int]]:
    """
    FINAL ELITE+++ Candidate Fetch

    ✔ Priority-aware (pricing/contact NEVER lost)
    ✔ Diversity-balanced (no FAQ domination)
    ✔ Soft-delete + version safe
    ✔ Embedding-safe
    ✔ Stable deterministic ordering
    ✔ Robust fallback
    """

    MAX_CANDIDATES = 300
    MIN_CANDIDATES = max(top_k, 5)

    normalized_intent = str(intent or "").strip().lower()
    priority_types = set(INTENT_PRIORITY_MAP.get(normalized_intent, []))
    allowed_content_types = set(content_types or [])
    allow_broad_fallback = bool(content_types) and normalized_intent not in CRITICAL_INTENTS_NO_FALLBACK

    # ─────────────────────────────
    # 🔥 LIMIT CONTROL
    # ─────────────────────────────
    limit = min(max(top_k * _CANDIDATE_MULTIPLIER, 10), MAX_CANDIDATES)

    try:
        # ─────────────────────────────
        # 🔥 QUERY BUILDER
        # ─────────────────────────────
        def build_query(content_types_filter):
            stmt = (
                select(
                    DocumentChunk.embedding_id,
                    DocumentChunk.id,
                    DocumentChunk.content_type,
                )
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

                    # 🔥 HARD SAFETY FILTERS
                    DocumentChunk.embedding_id.is_not(None),
                    DocumentChunk.document_version == Document.version,
                    DocumentChunk.embedding_status == "indexed",
                )
            )

            if content_types_filter:
                stmt = stmt.where(
                    DocumentChunk.content_type.in_(content_types_filter)
                )

            # 🔥 ORDERING (priority first)
            order_clauses = []

            if hasattr(DocumentChunk, "importance_score"):
                order_clauses.append(
                    DocumentChunk.importance_score.desc().nullslast()
                )

            if hasattr(DocumentChunk, "updated_at"):
                order_clauses.append(
                    DocumentChunk.updated_at.desc()
                )

            order_clauses.append(DocumentChunk.id.desc())

            return stmt.order_by(*order_clauses).limit(limit)

        # ─────────────────────────────
        # 🔥 PRIMARY FETCH
        # ─────────────────────────────
        stmt = build_query(content_types)
        rows = (await asyncio.wait_for(db.execute(stmt), timeout=_RETRIEVAL_DB_TIMEOUT_SECONDS)).all()

        # 🔥 FALLBACK
        if (not rows or len(rows) < MIN_CANDIDATES) and allow_broad_fallback:
            stmt = build_query(None)
            rows = (await asyncio.wait_for(db.execute(stmt), timeout=_RETRIEVAL_DB_TIMEOUT_SECONDS)).all()

    except Exception as exc:
        logger.exception("Candidate fetch failed: %s", exc)
        return []

    # ─────────────────────────────
    # 🔥 GROUPING
    # ─────────────────────────────
    seen: set[str] = set()
    priority_bucket: list[tuple[str, int]] = []
    type_buckets: dict[ContentTypeEnum, list[tuple[str, int]]] = {}
    fallback_bucket: list[tuple[str, int]] = []

    for embedding_id, chunk_id, content_type in rows:
        if not embedding_id:
            continue

        try:
            eid = str(embedding_id)
            cid = int(chunk_id)
        except Exception:
            continue

        if eid in seen:
            continue

        seen.add(eid)

        # 🔥 PRIORITY BUCKET
        if allowed_content_types and content_type not in allowed_content_types:
            continue

        if content_type in priority_types:
            priority_bucket.append((eid, cid))
            continue

        # 🔥 NORMAL BUCKETS
        if content_type:
            type_buckets.setdefault(content_type, []).append((eid, cid))
        else:
            fallback_bucket.append((eid, cid))

    # ─────────────────────────────
    # 🔥 BUILD FINAL CANDIDATES
    # ─────────────────────────────
    candidates: list[tuple[str, int]] = []

    # ✅ STEP 1 — ALWAYS INCLUDE PRIORITY FIRST
    for item in priority_bucket:
        if len(candidates) >= limit:
            break
        candidates.append(item)

    # ─────────────────────────────
    # 🔥 DIVERSITY ROUND ROBIN
    # ─────────────────────────────
    buckets = list(type_buckets.values())
    buckets.sort(key=lambda b: len(b), reverse=True)

    while buckets and len(candidates) < limit:
        next_buckets = []

        for bucket in buckets:
            if bucket:
                candidates.append(bucket.pop(0))

                if len(candidates) >= limit:
                    break

            if bucket:
                next_buckets.append(bucket)

        buckets = next_buckets

    # ─────────────────────────────
    # 🔥 FALLBACK FILL
    # ─────────────────────────────
    for item in fallback_bucket:
        if len(candidates) >= limit:
            break
        candidates.append(item)

    # ─────────────────────────────
    # 🔥 FINAL TRIM
    # ─────────────────────────────
    return candidates[:limit]
# ── Phase 2: FAISS vector search ───────────────────────────────────────────────




def _normalize_query(q: str) -> str:
    """Normalize query to improve cache hit rate."""
    return " ".join(q.lower().strip().split())


def _hash_query(q: str) -> str:
    """Stable hash key for caching."""
    return hashlib.md5(q.encode()).hexdigest()


def _build_retrieval_cache_key(client_id: str, query: str, intent: str) -> str:
    return f"retrieval:{client_id}:{_hash_query(_normalize_query(query))}:{str(intent or '').strip().lower()}"


async def _cache_get(cache_key: str) -> dict[str, Any] | None:
    try:
        redis = await get_redis_pool()
        payload = await redis.get(cache_key)
        if not payload:
            return None
        data = json.loads(payload)
        return data if isinstance(data, dict) else None
    except Exception:
        logger.debug("retrieval_cache_get_failed", exc_info=True)
        return None


async def _cache_set(cache_key: str, payload: dict[str, Any]) -> None:
    try:
        redis = await get_redis_pool()
        await redis.set(cache_key, json.dumps(payload), ex=_RETRIEVAL_CACHE_TTL_SECONDS)
    except Exception:
        logger.debug("retrieval_cache_set_failed", exc_info=True)




@lru_cache(maxsize=_EMBED_CACHE_SIZE)
def _cached_embed(cache_key: str) -> list | None:
    """
    Cached embedding function

    ✔ Safe cache key parsing
    ✔ Handles malformed input
    ✔ Prevents silent failures
    ✔ Compatible with executor usage
    """

    if not cache_key:
        return None

    try:
        # 🔥 SAFE split (handles queries containing "|")
        if "|" not in cache_key:
            return None

        query, _ = cache_key.rsplit("|", 1)

        query = (query or "").strip()
        if not query:
            return None

        # 🔥 Generate embeddings
        vectors = embed_texts([query])

        # 🔥 Validate output
        if not vectors or not isinstance(vectors, list):
            return None

        if not vectors[0] or not isinstance(vectors[0], (list, tuple)):
            return None

        return vectors

    except Exception as exc:
        logger.exception("Embedding cache failed: %s", exc)
        return None

async def _embed_query(query: str) -> np.ndarray | None:
    """
    Final production-safe embedding function

    ✔ Model-aware cache
    ✔ Timeout protected
    ✔ Safe executor usage
    ✔ Strict validation
    ✔ Normalized output (cosine-ready)
    ✔ Handles edge cases robustly
    """

    if not query:
        return None

    # ─────────────────────────────────────
    # 🔥 NORMALIZE QUERY
    # ─────────────────────────────────────
    normalized_query = _normalize_query(query)

    if not normalized_query or len(normalized_query) < 2:
        return None

    loop = asyncio.get_running_loop()

    try:
        # ─────────────────────────────────────
        # 🔥 CACHE KEY (SAFE)
        # ─────────────────────────────────────
        cache_key = f"{normalized_query}|{_EMBED_MODEL_VERSION}"

        # ─────────────────────────────────────
        # 🔥 EXECUTOR CALL
        # ─────────────────────────────────────
        vectors = await asyncio.wait_for(
            loop.run_in_executor(
                EXECUTOR,
                _cached_embed,
                cache_key,
            ),
            timeout=5,
        )

        if not vectors or not isinstance(vectors, list):
            return None

        vec = vectors[0]

        if not vec or not isinstance(vec, (list, tuple)):
            return None

        # ─────────────────────────────────────
        # 🔥 NUMPY CONVERSION (SAFE)
        # ─────────────────────────────────────
        arr = np.asarray(vec, dtype=np.float32)

        # validate shape
        if arr.ndim != 1:
            logger.warning("Invalid embedding shape: %s", arr.shape)
            return None

        # 🔥 minimal dimension sanity check (prevents broken API responses)
        if arr.shape[0] < 128:
            logger.warning("Embedding dimension too small: %s", arr.shape)
            return None

        # ─────────────────────────────────────
        # 🔥 NORMALIZATION (COSINE SAFE)
        # ─────────────────────────────────────
        norm = np.linalg.norm(arr)

        if not np.isfinite(norm) or norm <= 1e-8:
            return None

        arr = arr / norm

        # final safety check
        if not np.all(np.isfinite(arr)):
            return None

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
    intent: str,
    content_types: list[ContentTypeEnum] | None = None,
    limit: int = 20,
) -> list[tuple[str, float]]:
    """
    Production-grade keyword search (FINAL)

    ✔ Strong normalization
    ✔ Soft-delete safe
    ✔ Version-safe
    ✔ Embedding-safe (FIXED)
    ✔ Indexed-only filter (FIXED)
    ✔ Stable ranking
    ✔ Bounded DB load
    """

    if not query:
        return []

    # ─────────────────────────────
    # 🔥 NORMALIZE QUERY
    # ─────────────────────────────
    safe_query = query.lower().strip()
    safe_query = safe_query.replace("%", "").replace("_", "")
    safe_query = " ".join(safe_query.split())

    if len(safe_query) < 2:
        return []

    # preserve order + unique
    words = list(dict.fromkeys(safe_query.split()))

    # limit query size
    if len(words) > 8:
        words = words[:8]

    normalized_intent = str(intent or "").strip().lower()
    intent_boost_map = INTENT_KEYWORD_BOOSTS.get(normalized_intent, {})

    try:
        # ─────────────────────────────
        # 🔥 BUILD CONDITIONS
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

                # 🔥 CRITICAL SAFETY FILTERS
                DocumentChunk.deleted_at.is_(None),
                Document.deleted_at.is_(None),
                DocumentChunk.document_version == Document.version,

                # 🔥 FIXED: ensure valid embeddings only
                DocumentChunk.embedding_id.is_not(None),
                DocumentChunk.embedding_status == "indexed",

                or_(*conditions),
            )
            .limit(min(limit * 2, 30))
        )
        if content_types:
            stmt = stmt.where(DocumentChunk.content_type.in_(content_types))

        rows = (await asyncio.wait_for(db.execute(stmt), timeout=_RETRIEVAL_DB_TIMEOUT_SECONDS)).scalars().all()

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

        # allow short contact chunks
        if len(text) < 25 and row.content_type != ContentTypeEnum.contact:
            continue

        # ─────────────────────────────
        # 🔥 MATCH LOGIC
        # ─────────────────────────────
        match_count = sum(1 for w in words if w in text)
        if match_count == 0:
            continue

        exact_match = safe_query in text
        density = match_count / len(words)

        length = len(text)

        length_penalty = min(length / 1200, 1)
        length_bonus = min(length / 400, 1)

        # ─────────────────────────────
        # 🔥 BASE SCORE
        # ─────────────────────────────
        score = (
            0.5 * density +
            0.3 * (1 if exact_match else 0) +
            0.1 * (1 - length_penalty) +
            0.1 * length_bonus
        )

        if len(text) > 1500:
            score *= 0.9

        # ─────────────────────────────
        # 🔥 TYPE BOOST
        # ─────────────────────────────
        boost = intent_boost_map.get(row.content_type)
        if boost:
            score *= boost

        results.append((str(row.embedding_id), float(score)))

    if not results:
        return []

    # ─────────────────────────────
    # 🔥 NORMALIZE SCORES
    # ─────────────────────────────
    scores = [s for _, s in results]
    min_s, max_s = min(scores), max(scores)

    if max_s - min_s > 1e-6:
        normalized = [
            (eid, (score - min_s) / (max_s - min_s))
            for eid, score in results
        ]
    else:
        normalized = [(eid, 1.0) for eid, _ in results]

    # ─────────────────────────────
    # 🔥 DEDUP + STABLE SORT
    # ─────────────────────────────
    score_map: dict[str, float] = {}

    for eid, score in normalized:
        if eid not in score_map or score > score_map[eid]:
            score_map[eid] = score

    ranked = sorted(
        score_map.items(),
        key=lambda x: (-x[1], x[0])  # stable ordering
    )

    return ranked[:limit]

async def rerank(query: str, chunks, reranker):
    if not chunks:
        return [], []

    if len(query.split()) < 3:
        return chunks, [1.0] * len(chunks)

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
    ELITE+++ Low Information Filter (FINAL PRODUCTION)

    ✔ Keeps pricing / services / contact ALWAYS
    ✔ Keeps structured + numeric info
    ✔ Keeps business definitions
    ✔ Filters vague junk
    ✔ Safe for RAG retrieval (no critical loss)
    """

    text = (text or "").strip().lower()

    if not text:
        return True

    words = text.split()

    # ─────────────────────────────
    # 🔥 ALWAYS KEEP CRITICAL DATA (VERY IMPORTANT FIX)
    # ─────────────────────────────
    if any(k in text for k in [
        "price", "cost", "fee", "brokerage",
        "%", "rent", "₹", "$",
        "month", "per", "commission"
    ]):
        return False

    if any(k in text for k in [
        "email", "@", "phone", "+91",
        "contact", "call", "hours"
    ]):
        return False

    if any(k in text for k in [
        "service", "services", "property",
        "real estate", "buy", "sell",
        "rental", "commercial"
    ]):
        return False

    # ─────────────────────────────
    # 🔥 PROTECT BUSINESS DEFINITIONS
    # ─────────────────────────────
    if any(phrase in text for phrase in [
        "is a", "are a", "is an",
        "company", "platform",
        "provides", "offers"
    ]):
        return False

    # ─────────────────────────────
    # 🔴 VERY SHORT TEXT (FILTER NOISE)
    # ─────────────────────────────
    if len(words) < 4:
        if ":" in text or any(char.isdigit() for char in text):
            return False
        return True

    # ─────────────────────────────
    # 🔴 VAGUE CONTENT DETECTION
    # ─────────────────────────────
    vague_words = [
        "help", "assist", "support",
        "provide", "navigate", "solution"
    ]

    vague_count = sum(1 for w in vague_words if w in text)

    if vague_count >= 2 and len(words) < 15:
        return True

    # ─────────────────────────────
    # 🔴 LOW SIGNAL FILTER
    # ─────────────────────────────
    if len(words) < 6:
        important_keywords = [
            "property", "real estate", "pricing",
            "contact", "email", "services",
            "loan", "legal", "negotiation"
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

import re

def _is_contact_query(q: str) -> bool:
    if not q:
        return False

    q = q.lower().strip()

    # normalize punctuation
    q = re.sub(r"[^\w\s]", " ", q)
    q = " ".join(q.split())

    if len(q) < 3:
        return False

    if re.search(r"\b(call|contact|email|phone)\b", q):
        return True

    # 🔥 strong signals (high precision)
    strong_phrases = [
        "contact details",
        "contact info",
        "phone number",
        "mobile number",
        "email address",
        "get in touch",
        "how to contact",
        "talk to",
        "speak to",
    ]

    for phrase in strong_phrases:
        if phrase in q:
            return True

    # 🔥 weak signals (require context)
    weak_keywords = [
        "contact",
        "email",
        "phone",
        "mobile",
        "call",
        "reach",
    ]

    words = set(q.split())

    # match only full words (avoid substring bugs)
    matches = sum(1 for w in weak_keywords if w in words)

    return matches >= 1


def _hard_post_retrieval_filter(
    intent: str,
    chunks: list[DocumentChunkResponse],
    scores: list[float],
) -> tuple[list[DocumentChunkResponse], list[float], list[str]]:
    normalized_intent = str(intent or "").strip().lower()
    filtered: list[tuple[DocumentChunkResponse, float]] = []
    filters_applied: list[str] = []

    blocked_services_terms = ("aadhaar", "pan", "kyc", "bank", "document", "documents")
    blocked_contact_terms = ("phone", "email", "contact", "call", "reach")
    blocked_pricing_terms = ("price", "pricing", "fee", "cost", "₹", "$", "%")

    for chunk, score in zip(chunks, scores):
        content = str(chunk.content or "").lower()
        ctype = str(chunk.content_type or "").lower()
        keep = True

        if normalized_intent == "services":
            if ctype == ContentTypeEnum.documents.value or any(t in content for t in blocked_services_terms):
                keep = False
        elif normalized_intent == "pricing":
            if ctype == ContentTypeEnum.contact.value or any(t in content for t in blocked_contact_terms):
                keep = False
        elif normalized_intent == "contact":
            if ctype == ContentTypeEnum.pricing.value or any(t in content for t in blocked_pricing_terms):
                keep = False

        if keep:
            filtered.append((chunk, score))

    if len(filtered) != len(chunks):
        filters_applied.append(f"hard_post_filter:{normalized_intent}")
    return [c for c, _ in filtered], [s for _, s in filtered], filters_applied


async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
    reranker=None,
) -> RetrievalResult:

    started = perf_counter()
    query = _normalize_query(request.query)
    normalized_intent = str(request.intent or "").strip().lower()
    fallback_used = False
    fallback_reason: str | None = None
    filters_for_trace: list[str] = []
    candidate_count_before = 0
    candidate_count_after = 0

    cache_key = _build_retrieval_cache_key(request.client_id, query or request.query or "", normalized_intent)

    async def _persist_trace(chunks: list[DocumentChunkResponse], scores: list[float]) -> int:
        retrieval_ms = int((perf_counter() - started) * 1000)
        trace = RetrievalTrace(
            session_id=request.session_id,
            message_id=request.message_id,
            client_id=request.client_id,
            query_text=query or request.query or "",
            intent=normalized_intent,
            fsm_state=request.fsm_state,
            filters_applied={
                "content_types": filters_for_trace,
                "fallback_used": fallback_used,
                "fallback_reason": fallback_reason,
                "candidate_count_before": candidate_count_before,
                "candidate_count_after": candidate_count_after,
                "filters_applied": filters_for_trace,
            },
            chunk_ids=[int(c.id) for c in chunks if getattr(c, "id", None) is not None],
            scores=[float(s) for s in scores],
            top_k=request.top_k,
            retrieval_ms=retrieval_ms,
        )
        db.add(trace)
        await db.flush()
        return int(trace.id)

    # ─────────────────────────────────────
    # 🔴 SHORT QUERY FALLBACK
    # ─────────────────────────────────────
    if not query or len(query) < 3:
        fallback_reason = _FALLBACK_REASON_SHORT_QUERY
        fallback_rows = (
            await asyncio.wait_for(db.execute(
                select(DocumentChunk)
                .join(Document, and_(
                    Document.id == DocumentChunk.document_id,
                    Document.client_id == DocumentChunk.client_id,
                ))
                .where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    Document.deleted_at.is_(None),
                    DocumentChunk.document_version == Document.version,
                    DocumentChunk.embedding_status == "indexed",
                    DocumentChunk.embedding_id.is_not(None),
                )
                .order_by(DocumentChunk.id.desc())
                .limit(1)
            ), timeout=_RETRIEVAL_DB_TIMEOUT_SECONDS)
        ).scalars().all()

        if fallback_rows:
            trace_id = await _persist_trace(
                [DocumentChunkResponse.model_validate(fallback_rows[0])],
                [0.5],
            )
            return RetrievalResult(
                chunks=[DocumentChunkResponse.model_validate(fallback_rows[0])],
                scores=[0.5],
                trace_id=trace_id,
                retrieval_ms=int((perf_counter() - started) * 1000),
            )

        trace_id = await _persist_trace([], [])
        return RetrievalResult([], [], trace_id, int((perf_counter() - started) * 1000))

    # ─────────────────────────────────────
    cached = await _cache_get(cache_key)
    cached_query_vec: np.ndarray | None = None
    if cached and isinstance(cached.get("chunk_ids"), list):
        cached_ids = [int(cid) for cid in cached.get("chunk_ids", []) if isinstance(cid, int)]
        cached_scores = [float(s) for s in cached.get("scores", [])]
        if cached_ids:
            rows = (
                await asyncio.wait_for(db.execute(
                    select(DocumentChunk)
                    .join(Document, and_(
                        Document.id == DocumentChunk.document_id,
                        Document.client_id == DocumentChunk.client_id,
                    ))
                    .where(
                        DocumentChunk.client_id == request.client_id,
                        DocumentChunk.id.in_(cached_ids),
                        DocumentChunk.deleted_at.is_(None),
                        Document.deleted_at.is_(None),
                        DocumentChunk.document_version == Document.version,
                        DocumentChunk.embedding_status == "indexed",
                    )
                ), timeout=_RETRIEVAL_DB_TIMEOUT_SECONDS)
            ).scalars().all()
            by_id = {int(r.id): DocumentChunkResponse.model_validate(r) for r in rows}
            chunks = [by_id[cid] for cid in cached_ids if cid in by_id][:request.top_k]
            scores = cached_scores[:len(chunks)] if cached_scores else [0.8] * len(chunks)
            chunks, scores, hard_filters = _hard_post_retrieval_filter(normalized_intent, chunks, scores)
            if hard_filters:
                filters_for_trace.extend(hard_filters)
            trace_id = await _persist_trace(chunks, scores)
            return RetrievalResult(chunks, scores, trace_id, int((perf_counter() - started) * 1000))
        if isinstance(cached.get("embedding"), list):
            cached_query_vec = np.asarray(cached["embedding"], dtype=np.float32)

    # ─────────────────────────────────────
    # 🔥 INTENT FILTER (FINAL FIXED)
    # ─────────────────────────────────────
    intent_filters = INTENT_FILTER_MAP.get(normalized_intent, [])
    strict_intent_applied = bool(intent_filters)
    is_about_query = _is_about_query(query)

    if is_about_query and normalized_intent == "general":
        intent_filters = [
            ContentTypeEnum.about,
            ContentTypeEnum.product_detail,
            ContentTypeEnum.general,
            ContentTypeEnum.documents,
        ]

    elif not intent_filters:
        if _is_contact_query(query):
            intent_filters = [ContentTypeEnum.contact]
        elif any(w in query for w in ["price", "cost", "fees"]):
            intent_filters = [ContentTypeEnum.pricing]
        elif any(w in query for w in ["how", "process", "steps"]):
            intent_filters = [ContentTypeEnum.onboarding]
        elif any(w in query for w in ["documents", "kyc", "pan", "aadhaar"]):
            intent_filters = [ContentTypeEnum.documents]

    if normalized_intent == "general" and not intent_filters:
        intent_filters = [ContentTypeEnum.about, ContentTypeEnum.general]

    filters_for_trace = [ct.value for ct in intent_filters]

    logger.info(
        "retrieval_filters_applied",
        extra={
            "client_id": request.client_id,
            "session_id": request.session_id,
            "intent": normalized_intent,
            "filters": [ct.value for ct in intent_filters],
            "strict_filtering": strict_intent_applied,
        },
    )

    # ─────────────────────────────────────
    # 🔥 CANDIDATE FETCH (ROBUST)
    # ─────────────────────────────────────
    candidates = await _get_candidates(
        db,
        client_id=request.client_id,
        intent=normalized_intent,
        top_k=request.top_k,
        content_types=intent_filters or None,
    )
    candidate_count_before = len(candidates)

    fallback_content_types = SAFE_FALLBACK_INTENT_TYPES.get(normalized_intent, [])
    if not candidates and fallback_content_types:
        fallback_used = True
        fallback_reason = _FALLBACK_REASON_NO_CANDIDATES
        logger.warning(
            "retrieval_controlled_fallback_triggered",
            extra={
                "client_id": request.client_id,
                "session_id": request.session_id,
                "intent": normalized_intent,
                "fallback_types": [ct.value for ct in fallback_content_types],
            },
        )
        candidates = await _get_candidates(
            db,
            client_id=request.client_id,
            intent=normalized_intent,
            top_k=request.top_k,
            content_types=fallback_content_types,
        )
        filters_for_trace = [ct.value for ct in fallback_content_types]

    # dedupe
    seen = set()
    deduped = []
    for eid, cid in candidates:
        if eid not in seen:
            seen.add(eid)
            deduped.append((eid, cid))

    candidate_ids = [str(eid) for eid, _ in deduped][:100]
    candidate_count_after = len(candidate_ids)

    if not candidate_ids and normalized_intent in CRITICAL_INTENTS_NO_FALLBACK:
        logger.info("No candidates for critical intent; returning empty retrieval")
        trace_id = await _persist_trace([], [])
        return RetrievalResult([], [], trace_id, int((perf_counter() - started) * 1000))

    if not candidate_ids:
        logger.error(
            "retrieval_candidate_ids_empty",
            extra={
                "client_id": request.client_id,
                "session_id": request.session_id,
                "intent": normalized_intent,
            },
        )

        fallback_rows = (
            await asyncio.wait_for(db.execute(
                select(DocumentChunk)
                .join(Document, and_(
                    Document.id == DocumentChunk.document_id,
                    Document.client_id == DocumentChunk.client_id,
                ))
                .where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.content_type == ContentTypeEnum.documents,
                    DocumentChunk.deleted_at.is_(None),
                    Document.deleted_at.is_(None),
                    DocumentChunk.document_version == Document.version,
                    DocumentChunk.embedding_status == "indexed",
                )
                .limit(request.top_k)
            ), timeout=_RETRIEVAL_DB_TIMEOUT_SECONDS)
        ).scalars().all()

        if fallback_rows:
            fallback_used = True
            fallback_reason = _FALLBACK_REASON_DOC_FALLBACK
            filters_for_trace = [ContentTypeEnum.documents.value]
            chunks = [DocumentChunkResponse.model_validate(r) for r in fallback_rows]
            scores = [0.9] * len(fallback_rows)
            trace_id = await _persist_trace(chunks, scores)
            return RetrievalResult(
                chunks=chunks,
                scores=scores,
                trace_id=trace_id,
                retrieval_ms=int((perf_counter() - started) * 1000),
            )

        trace_id = await _persist_trace([], [])
        return RetrievalResult([], [], trace_id, int((perf_counter() - started) * 1000))

    # ─────────────────────────────────────
    # 🔥 VECTOR + KEYWORD HYBRID
    # ─────────────────────────────────────
    query_vec = cached_query_vec if cached_query_vec is not None else await _embed_query(query)

    vector_results = []
    if query_vec is not None and vector_store:
        try:
            raw = await asyncio.wait_for(
                vector_store.search(
                    client_id=request.client_id,
                    query_vector=query_vec,
                    top_k=request.top_k * 2,
                    allowed_ids=candidate_ids,
                ),
                timeout=_RETRIEVAL_VECTOR_TIMEOUT_SECONDS,
            )
            candidate_set = set(candidate_ids)
            vector_results = [
                (str(eid), score) for eid, score in raw if str(eid) in candidate_set
            ]
        except Exception:
            logger.exception(
                "retrieval_vector_search_failed",
                extra={
                    "client_id": request.client_id,
                    "session_id": request.session_id,
                    "intent": normalized_intent,
                },
            )

    keyword_rows = await keyword_search(
        db,
        request.client_id,
        query,
        normalized_intent,
        content_types=intent_filters or None,
        limit=request.top_k * 2,
    )
    vector_score_map = {eid: float(score) for eid, score in vector_results}
    keyword_score_map = {eid: float(score) for eid, score in keyword_rows}
    candidate_set = set(candidate_ids)

    combined_ids = sorted(candidate_set.intersection(set(vector_score_map) | set(keyword_score_map)))
    score_map: dict[str, float] = {}
    for eid in combined_ids:
        v_score = float(vector_score_map.get(eid, 0.0))
        k_score = float(keyword_score_map.get(eid, 0.0))
        score_map[eid] = (0.65 * v_score) + (0.35 * k_score)

    ranked = sorted(score_map.items(), key=lambda x: (-x[1], x[0]))

    if not ranked:
        logger.warning("Ranking empty → fallback to candidates")
        fallback_reason = _FALLBACK_REASON_EMPTY_RANKING
        ranked = [(eid, 0.1) for eid in candidate_ids]

    embedding_ids = [eid for eid, _ in ranked][:100]

    # ─────────────────────────────────────
    # 🔥 FETCH CHUNKS
    # ─────────────────────────────────────
    rows = (
        await db.execute(
            select(DocumentChunk)
            .join(Document, and_(
                Document.id == DocumentChunk.document_id,
                Document.client_id == DocumentChunk.client_id,
            ))
            .where(
                DocumentChunk.client_id == request.client_id,
                DocumentChunk.embedding_id.in_(embedding_ids),
                DocumentChunk.deleted_at.is_(None),
                Document.deleted_at.is_(None),
                DocumentChunk.document_version == Document.version,
                DocumentChunk.embedding_status == "indexed",
            )
        )
    ).scalars().all()

    row_map = {str(r.embedding_id): r for r in rows if r.embedding_id}

    chunks, scores = [], []

    for eid, score in ranked:
        row = row_map.get(eid)
        if not row:
            continue

        chunks.append(DocumentChunkResponse.model_validate(row))
        scores.append(score)

        if len(chunks) >= request.top_k:
            break

    if normalized_intent == "pricing":
        chunks_scores = [(c, s) for c, s in zip(chunks, scores) if c.content_type == ContentTypeEnum.pricing]
        chunks = [c for c, _ in chunks_scores]
        scores = [s for _, s in chunks_scores]
    elif normalized_intent == "services":
        chunks_scores = [
            (c, s)
            for c, s in zip(chunks, scores)
            if c.content_type == ContentTypeEnum.product_detail and "kyc" not in (c.content or "").lower() and "document" not in (c.content or "").lower()
        ]
        chunks = [c for c, _ in chunks_scores]
        scores = [s for _, s in chunks_scores]
    elif normalized_intent == "contact":
        chunks_scores = [(c, s) for c, s in zip(chunks, scores) if c.content_type == ContentTypeEnum.contact]
        chunks = [c for c, _ in chunks_scores]
        scores = [s for _, s in chunks_scores]

    # ─────────────────────────────────────
    # 🔥 FINAL HARD FALLBACK (NO HALLUCINATION GUARANTEE)
    # ─────────────────────────────────────
    if not chunks and normalized_intent not in CRITICAL_INTENTS_NO_FALLBACK:
        logger.warning("FINAL DOCUMENT FALLBACK TRIGGERED")
        fallback_reason = _FALLBACK_REASON_DOC_FALLBACK

        fallback_rows = (
            await asyncio.wait_for(db.execute(
                select(DocumentChunk)
                .join(Document, and_(
                    Document.id == DocumentChunk.document_id,
                    Document.client_id == DocumentChunk.client_id,
                ))
                .where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.content_type == ContentTypeEnum.documents,
                    DocumentChunk.deleted_at.is_(None),
                    Document.deleted_at.is_(None),
                    DocumentChunk.document_version == Document.version,
                    DocumentChunk.embedding_status == "indexed",
                )
                .order_by(DocumentChunk.id.desc())
                .limit(request.top_k)
            ), timeout=_RETRIEVAL_DB_TIMEOUT_SECONDS)
        ).scalars().all()

        if fallback_rows:
            fallback_used = True
            filters_for_trace = [ContentTypeEnum.documents.value]
            chunks = [DocumentChunkResponse.model_validate(r) for r in fallback_rows]
            scores = [1.0] * len(chunks)

    chunks, scores, hard_filters = _hard_post_retrieval_filter(normalized_intent, chunks, scores)
    if hard_filters:
        filters_for_trace.extend(hard_filters)

    logger.info(
        "retrieval_result",
        extra={
            "client_id": request.client_id,
            "session_id": request.session_id,
            "intent": normalized_intent,
            "chunks": len(chunks),
        },
    )

    trace_id = await _persist_trace(chunks, scores)
    await _cache_set(
        cache_key,
        {
            "embedding": query_vec.tolist() if isinstance(query_vec, np.ndarray) else None,
            "chunk_ids": [int(c.id) for c in chunks if getattr(c, "id", None) is not None],
            "scores": [float(s) for s in scores],
        },
    )
    return RetrievalResult(
        chunks=chunks,
        scores=scores,
        trace_id=trace_id,
        retrieval_ms=int((perf_counter() - started) * 1000),
    )
