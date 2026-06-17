


from __future__ import annotations

"""
retriever.py(new) — Metadata-Filtered RAG Retrieval Service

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
import re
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



# Load once (global)


logger = logging.getLogger(__name__)

# ── Intent → content_type filter map ──────────────────────────────────────────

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
    "services": [
    ContentTypeEnum.product_detail,
    ContentTypeEnum.use_cases,
    ContentTypeEnum.general,
    ContentTypeEnum.about,],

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
    "general": [
    ContentTypeEnum.product_detail,
    ContentTypeEnum.use_cases,
    ContentTypeEnum.general,
],
}

INTENT_PRIORITY_MAP: dict[str, list[ContentTypeEnum]] = {
    "pricing": [ContentTypeEnum.pricing],
    "contact": [ContentTypeEnum.contact],
    "services": [ContentTypeEnum.product_detail, ContentTypeEnum.use_cases],
    "product_inquiry": [ContentTypeEnum.product_detail, ContentTypeEnum.use_cases],
    "documents": [ContentTypeEnum.documents],
}

CRITICAL_INTENTS_NO_FALLBACK = {"pricing", "contact"}
SAFE_FALLBACK_INTENT_TYPES: dict[str, list[ContentTypeEnum]] = {
    "pricing": [ContentTypeEnum.general],
    "services": [ContentTypeEnum.product_detail, ContentTypeEnum.use_cases,ContentTypeEnum.general,
        ContentTypeEnum.about,
        ContentTypeEnum.faq,],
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
    "general": {
        ContentTypeEnum.product_detail: 1.12,
        ContentTypeEnum.use_cases: 1.1,
        ContentTypeEnum.faq: 0.88,
    },
}

# Candidate pool multiplier — fetch top_k * _CANDIDATE_MULTIPLIER from DB
# to give FAISS enough candidates to rank before applying top_k cutoff.
_CANDIDATE_MULTIPLIER = 15


# ── Dataclasses ────────────────────────────────────────────────────────────────

# @dataclass(slots=True)
# class RetrievalRequest:
#     query:      str
#     client_id:  str
#     session_id: str
#     message_id: int
#     intent:     str
#     fsm_state:  str | None
#     requirement_context: str | None = None
#     content_type: str | None = None
#     top_k:      int = 5
@dataclass(slots=True)
class RetrievalRequest:
    query: str
    client_id: str
    session_id: str
    message_id: int | None = None
    intent: str = "general"
    fsm_state: str | None = None
    requirement_context: str | None = None
    content_type: str | None = None
    top_k: int = 5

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
    preferred_content_types = set(content_types or [])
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
        rows = (await db.execute(stmt)).all()

        # 🔥 FALLBACK
        if (not rows or len(rows) < MIN_CANDIDATES) and allow_broad_fallback:
            stmt = build_query(None)
            rows = (await db.execute(stmt)).all()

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
        if content_type in priority_types or content_type in preferred_content_types:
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
    logger.warning(
        "GET_CANDIDATES_DEBUG",
        extra={
            "candidate_count": len(candidates),
        },
    )
    return candidates[:limit]
# ── Phase 2: FAISS vector search ───────────────────────────────────────────────




def _normalize_query(q: str) -> str:
    """Normalize query to improve cache hit rate."""
    return " ".join(q.lower().strip().split())


def _hash_query(q: str) -> str:
    """Stable hash key for caching."""
    return hashlib.md5(q.encode()).hexdigest()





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
            or_(
                DocumentChunk.content.ilike(f"%{word}%"),
                DocumentChunk.section_title.ilike(f"%{word}%"),
            )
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

        rows = (await db.execute(stmt)).scalars().all()

    except Exception as exc:
        logger.exception("Keyword search failed: %s", exc)
        return []

    results: list[tuple[str, float]] = []

    for row in rows:
        if not row.embedding_id:
            continue

        text = (
            f"{row.section_title or ''} "
            f"{row.content or ''}"
        ).lower().strip()
        if not text:
            continue

        # allow short contact chunks
        if len(text) < 25 and row.content_type != ContentTypeEnum.contact:
            continue

        # ─────────────────────────────
        # 🔥 MATCH LOGIC
        # ─────────────────────────────
        match_count = sum(
            1
            for w in words
            if re.search(rf"\b{re.escape(w)}\b", text)
        )
        if match_count == 0:
            continue

        query_terms = set(words)
        text_terms = set(re.findall(r"[a-z0-9]+", text))

        exact_match = query_terms.issubset(text_terms)
        partial_overlap = len(query_terms.intersection(text_terms))
        density = match_count / len(words)

        length = len(text)

        length_penalty = min(length / 1200, 1)
        length_bonus = min(length / 400, 1)

        # ─────────────────────────────
        # 🔥 BASE SCORE
        # ─────────────────────────────
        score = (
                0.45 * density +
                0.3 * (1 if exact_match else 0) +
                0.15 * (partial_overlap / max(len(query_terms), 1)) +
                0.1 * (1 - length_penalty)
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
        "who are you",
        "about",
        "about us",
        "your company",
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


def _apply_content_type_score_bias(
    *,
    query,
    intent: str,
    content_type: ContentTypeEnum | None,
    score: float,
) -> float:
    normalized_intent = str(intent or "").strip().lower()
    boosted = float(score)

    if normalized_intent == "general":
        if _is_about_query(query):
            if content_type == ContentTypeEnum.about:
                boosted *= 1.3
            elif content_type in {
                ContentTypeEnum.product_detail,
                ContentTypeEnum.use_cases
            }:
                boosted *= 0.9
            elif content_type == ContentTypeEnum.faq:
                boosted *= 0.75

        else:
            if content_type in {
                ContentTypeEnum.product_detail,
                ContentTypeEnum.use_cases
            }:
                boosted *= 1.12
            elif content_type == ContentTypeEnum.faq:
                boosted *= 0.8

    return boosted


def _has_numeric_query_signal(query: str) -> bool:
    text = str(query or "").strip().lower()
    if not text:
        return False
    return bool(
        re.search(r"\d", text)
        and (
            re.search(r"\b\d+\s*[a-zA-Z]{1,8}\b", text)
            or re.search(r"(<=?|>=?|under|within|between)\s*\d", text)
            or any(sep in text for sep in ["/", "-", " in "])
        )
    )


def _content_type_soft_priority(content_type: ContentTypeEnum | None) -> int:
    if content_type in {ContentTypeEnum.product_detail, ContentTypeEnum.use_cases}:
        return 3
    if content_type in {ContentTypeEnum.pricing, ContentTypeEnum.contact}:
        return 2
    if content_type in {ContentTypeEnum.faq, ContentTypeEnum.general}:
        return 0
    return 1


def _requirement_terms(
    text: str | None,
) -> set[str]:

    if not text:
        return set()

    try:
        data = json.loads(text)

        if isinstance(data, dict):

            terms: set[str] = set()

            for value in data.values():

                if value is None:
                    continue

                terms.update(
                    token
                    for token in re.findall(
                        r"[a-z0-9]+",
                        str(value).lower(),
                    )
                    if len(token) >= 3
                )

            return terms

    except Exception:
        pass

    return {
        token
        for token in re.findall(
            r"[a-z0-9]+",
            str(text).lower(),
        )
        if len(token) >= 3
    }

def _apply_soft_score(
    *,
    base_score: float,
    content_type: ContentTypeEnum | None,
    preferred_types: set[ContentTypeEnum],
    section_title: str | None,
    chunk_content: str,
    requirement_terms: set[str],
) -> float:

    score = float(base_score)

    # Preferred content types
    if content_type in preferred_types:
        score *= 1.20

    # FAQ usually less useful for direct retrieval
    elif content_type == ContentTypeEnum.faq:
        score *= 0.85

    # Structured business content
    if content_type in {
        ContentTypeEnum.product_detail,
        ContentTypeEnum.use_cases,
    }:
        score *= 1.10

    # High-value retrieval targets
    if content_type in {
        ContentTypeEnum.pricing,
        ContentTypeEnum.contact,
    }:
        score *= 1.15

    # Requirement overlap scoring
    if requirement_terms:

        chunk_terms = _requirement_terms(
            chunk_content
        )

        matches = len(
            chunk_terms.intersection(
                requirement_terms
            )
        )

        if matches:
            score *= (
                1 + min(
                    matches * 0.15,
                    0.75,
                )
            )

        # Section title relevance
        section_terms = _requirement_terms(
            section_title
        )

        section_matches = len(
            section_terms.intersection(
                requirement_terms
            )
        )

        if section_matches:
            score *= (
                1 + min(
                    section_matches * 0.20,
                    0.40,
                )
            )

    return score

def _apply_diversity_control(
    chunks: list[DocumentChunkResponse],
    scores: list[float],
    *,
    top_k: int,
) -> tuple[list[DocumentChunkResponse], list[float]]:
    if not chunks or not scores:
        return [], []

    paired = list(zip(chunks, scores))
    selected: list[tuple[DocumentChunkResponse, float]] = []
    faq_count = 0

    for chunk, score in paired:
        is_faq = chunk.content_type == ContentTypeEnum.faq
        if is_faq and faq_count >= 2:
            continue
        if is_faq:
            faq_count += 1
        selected.append((chunk, score))
        if len(selected) >= top_k:
            break

    has_non_faq = any(c.content_type != ContentTypeEnum.faq for c, _ in selected)
    if not has_non_faq:
        for chunk, score in paired:
            if chunk.content_type != ContentTypeEnum.faq:
                if selected:
                    selected[-1] = (chunk, score)
                else:
                    selected.append((chunk, score))
                break

    return [c for c, _ in selected[:top_k]], [s for _, s in selected[:top_k]]


async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
    reranker=None,
) -> RetrievalResult:

    started = perf_counter()
    query = _normalize_query(request.query)
    normalized_intent = str(request.intent or "").strip().lower()
    strict_no_fallback_intents = {"pricing", "contact"}
    min_score_threshold = 0.15
    fallback_used = False
    filters_for_trace: list[str] = []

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
            },
            chunk_ids=[int(c.id) for c in chunks if getattr(c, "id", None) is not None],
            scores=[float(s) for s in scores],
            top_k=request.top_k,
            retrieval_ms=retrieval_ms,
        )
        try:
            db.add(trace)

            await db.flush()

            return trace.id

        except Exception:

            logger.exception(
                "Failed to persist retrieval trace"
            )

            await db.rollback()

            return None

    # ─────────────────────────────────────
    # 🔴 SHORT QUERY FALLBACK
    # ─────────────────────────────────────
    if not query or (len(query) < 3 and not _has_numeric_query_signal(query)):
        logger.info(
            "short_query_detected",
            extra={
                "client_id": request.client_id,
                "session_id": request.session_id,
                "intent": normalized_intent,
                "query": query,
            },
        )

        # For critical intents → return empty safely
        if normalized_intent in strict_no_fallback_intents:
            trace_id = await _persist_trace([], [])
            return RetrievalResult(
                [],
                [],
                trace_id,
                int((perf_counter() - started) * 1000),
            )

        # Let orchestrator/LLM ask clarification instead of random retrieval
        trace_id = await _persist_trace([], [])

        return RetrievalResult(
            chunks=[],
            scores=[],
            trace_id=trace_id,
            retrieval_ms=int((perf_counter() - started) * 1000),
        )
    # ─────────────────────────────────────
    # 🔥 INTENT FILTER (FINAL FIXED)
    # ─────────────────────────────────────
    intent_filters = INTENT_FILTER_MAP.get(normalized_intent, [])
    if request.content_type:
        try:
            intent_filters = [ContentTypeEnum(request.content_type)]
        except ValueError:
            logger.warning("invalid_content_type_filter", extra={"content_type": request.content_type})


    is_about_query = _is_about_query(query)

    if is_about_query and normalized_intent == "general":
        intent_filters = [
            ContentTypeEnum.about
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
        intent_filters = [ContentTypeEnum.general]
    strict_intent_applied = bool(intent_filters)
    preferred_types = set(intent_filters)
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

    fallback_content_types = SAFE_FALLBACK_INTENT_TYPES.get(normalized_intent, [])
    if normalized_intent in strict_no_fallback_intents and not candidates:
        trace_id = await _persist_trace([], [])
        return RetrievalResult([], [], trace_id, int((perf_counter() - started) * 1000))
    if not candidates and fallback_content_types:
        fallback_used = True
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
    logger.warning(
        "RETRIEVAL_CANDIDATES_DEBUG",
        extra={
            "candidate_count": len(candidate_ids),
            "candidate_sample": candidate_ids[:10],
            "query": request.query,
        },
    )

    if not candidate_ids and normalized_intent in CRITICAL_INTENTS_NO_FALLBACK:
        logger.info("No candidates for critical intent; returning empty retrieval")
        trace_id = await _persist_trace([], [])
        return RetrievalResult([], [], trace_id, int((perf_counter() - started) * 1000))

    if not candidate_ids:
        logger.warning(
            "retrieval_candidate_ids_empty",
            extra={
                "client_id": request.client_id,
                "session_id": request.session_id,
                "intent": normalized_intent,
            },
        )

        trace_id = await _persist_trace([], [])

        return RetrievalResult(
            chunks=[],
            scores=[],
            trace_id=trace_id,
            retrieval_ms=int((perf_counter() - started) * 1000),
        )

    # ─────────────────────────────────────
    # 🔥 VECTOR + KEYWORD HYBRID
    # ─────────────────────────────────────
    query_vec = await _embed_query(query)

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
                timeout=5,
            )
            logger.warning(
                "VECTOR_SEARCH_RESULTS_DEBUG",
                extra={
                    "raw_count": len(raw),
                    "raw_sample": raw[:5],
                },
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
    logger.warning(
        "KEYWORD_SEARCH_DEBUG",
        extra={
            "keyword_count": len(keyword_rows),
            "query": request.query,
        },
    )
    vector_score_map = {eid: float(score) for eid, score in vector_results}
    keyword_score_map = {eid: float(score) for eid, score in keyword_rows}
    candidate_set = set(candidate_ids)

    combined_ids = sorted(candidate_set.intersection(set(vector_score_map) | set(keyword_score_map)))
    score_map: dict[str, float] = {}
    for eid in combined_ids:
        v_score = float(vector_score_map.get(eid, 0.0))
        k_score = float(keyword_score_map.get(eid, 0.0))
        score_map[eid] = (0.55 * v_score) + (0.45 * k_score)

    ranked = sorted(score_map.items(), key=lambda x: (-x[1], x[0]))

    MIN_SCORE_THRESHOLD = 0.25

    ranked = [
        (eid, score)
        for eid, score in ranked
        if score >= MIN_SCORE_THRESHOLD
    ]
    logger.warning(
        "HYBRID_RETRIEVAL_DEBUG",
        extra={
            "candidate_count": len(candidate_ids),
            "vector_count": len(vector_results),
            "keyword_count": len(keyword_rows),
            "combined_count": len(combined_ids),
            "ranked_count": len(ranked),
            "threshold": MIN_SCORE_THRESHOLD,
        },
    )
    if not ranked:

        trace_id = await _persist_trace([], [])
        return RetrievalResult(
            chunks=[],
            scores=[],
            trace_id=trace_id,
            retrieval_ms=int((perf_counter() - started) * 1000),
        )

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
    requirement_terms = _requirement_terms(request.requirement_context)
    MAX_RANKING_POOL = max(
        request.top_k * 5,
        20,
    )
    for eid, score in ranked:
        row = row_map.get(eid)
        if not row:
            continue

        base_adjusted_score = _apply_soft_score(
            base_score=score,
            content_type=row.content_type,
            preferred_types=preferred_types,
            section_title=row.section_title,
            chunk_content=(
                f"{row.section_title or ''} "
                f"{row.content or ''}"
            ),
            requirement_terms=requirement_terms,
        )

        adjusted_score = _apply_content_type_score_bias(
            query=query,
            intent=normalized_intent,
            content_type=row.content_type,
            score=base_adjusted_score,
        )
        chunks.append(DocumentChunkResponse.model_validate(row))
        scores.append(adjusted_score)

        if len(chunks) >= MAX_RANKING_POOL:
            break

    if chunks and scores:
        paired = sorted(
            zip(chunks, scores),
            key=lambda x: (
                x[1],
                _content_type_soft_priority(getattr(x[0], "content_type", None)),
            ),
            reverse=True,
        )
        chunks = [c for c, _ in paired]
        scores = [s for _, s in paired]
        chunks, scores = _apply_diversity_control(chunks, scores, top_k=MAX_RANKING_POOL,)

        # Strict about-query cleanup
        if is_about_query:
            chunks_scores = [
                (c, s)
                for c, s in zip(chunks, scores)
                if c.content_type == ContentTypeEnum.about
            ]

            if chunks_scores:
                chunks = [c for c, _ in chunks_scores]
                scores = [s for _, s in chunks_scores]

        if reranker and chunks:
            chunks, rerank_scores = await rerank(query, chunks, reranker)
            if rerank_scores:
                scores = rerank_scores
        chunks = chunks[:request.top_k]
        scores = scores[:request.top_k]
    pre_intent_chunks = list(chunks)
    pre_intent_scores = list(scores)

    if normalized_intent == "pricing":
        chunks_scores = [(c, s) for c, s in zip(chunks, scores) if c.content_type == ContentTypeEnum.pricing]
        chunks = [c for c, _ in chunks_scores]
        scores = [s for _, s in chunks_scores]
    elif normalized_intent == "services":
        chunks_scores = [
            (c, s)
            for c, s in zip(chunks, scores)
            if c.content_type in {
                ContentTypeEnum.product_detail,
                ContentTypeEnum.use_cases
            }
               and "kyc" not in (c.content or "").lower()
               and "document" not in (c.content or "").lower()
        ]

        chunks = [c for c, _ in chunks_scores]
        scores = [s for _, s in chunks_scores]
    elif normalized_intent == "contact":
        chunks_scores = [(c, s) for c, s in zip(chunks, scores) if c.content_type == ContentTypeEnum.contact]
        chunks = [c for c, _ in chunks_scores]
        scores = [s for _, s in chunks_scores]

    if not chunks and pre_intent_chunks and normalized_intent not in strict_no_fallback_intents:
        logger.info(
            "intent_chunk_filter_fallback",
            extra={
                "client_id": request.client_id,
                "session_id": request.session_id,
                "intent": normalized_intent,
                "original_count": len(pre_intent_chunks),
            },
        )
        chunks = pre_intent_chunks
        scores = pre_intent_scores
    elif not chunks and normalized_intent in strict_no_fallback_intents:
        trace_id = await _persist_trace([], [])
        return RetrievalResult([], [], trace_id, int((perf_counter() - started) * 1000))

    if chunks:
        logger.info(
            "retrieval_scores",
            extra={
                "client_id": request.client_id,
                "session_id": request.session_id,
                "intent": normalized_intent,
                "scores": [round(float(s), 4) for s in scores[: request.top_k]],
            },
        )

    max_score = max(scores) if scores else 0.0
    fallback_triggered = (not chunks) or (max_score < min_score_threshold)
    if fallback_triggered:
        logger.info(
            "fallback_triggered",
            extra={
                "client_id": request.client_id,
                "session_id": request.session_id,
                "intent": normalized_intent,
                "reason": "no_chunks_or_low_score",
                "max_score": float(max_score),
            },
        )
        if normalized_intent == "product_inquiry":
            logger.warning(
                "PRODUCT_INQUIRY_SOFT_FALLBACK",
                extra={
                    "query": query,
                    "max_score": float(max_score),
                },
            )

            chunks = pre_intent_chunks[:request.top_k]
            scores = pre_intent_scores[:request.top_k]
        if pre_intent_chunks:
            chunks = pre_intent_chunks[: request.top_k]
            scores = pre_intent_scores[: request.top_k]

    if not chunks and normalized_intent not in CRITICAL_INTENTS_NO_FALLBACK:
        logger.warning(
            "retrieval_no_relevant_chunks",
            extra={
                "client_id": request.client_id,
                "session_id": request.session_id,
                "intent": normalized_intent,
            },
        )

    trace_id = await _persist_trace(chunks, scores)
    return RetrievalResult(
        chunks=chunks,
        scores=scores,
        trace_id=trace_id,
        retrieval_ms=int((perf_counter() - started) * 1000),
    )
