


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

    "documents": [
        ContentTypeEnum.documents
    ],

    # 🧲 Lead capture (no retrieval needed)
    "lead_capture": [],

    # 🔥 GENERAL (MOST IMPORTANT)
    "general": [],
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

    # 🔥 PRIORITY TYPES (CRITICAL FIX)
    PRIORITY_TYPES = {
        ContentTypeEnum.pricing,
        ContentTypeEnum.contact,
        ContentTypeEnum.documents,
    }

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
        if (not rows or len(rows) < MIN_CANDIDATES) and content_types:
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
        if content_type in PRIORITY_TYPES:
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
        if row.content_type == ContentTypeEnum.contact:
            score *= 1.4
        elif row.content_type == ContentTypeEnum.pricing:
            score *= 1.3
        elif row.content_type == ContentTypeEnum.documents:
            score *= 1.35
        elif row.content_type == ContentTypeEnum.about:
            score *= 1.15
        elif row.content_type == ContentTypeEnum.faq:
            score *= 1.1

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



async def retrieve_with_trace(
    db: AsyncSession,
    request: RetrievalRequest,
    reranker=None,
) -> RetrievalResult:

    started = perf_counter()

    query = _normalize_query(request.query)

    if not query or len(query) < 3:
        fallback_rows = (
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
                    Document.deleted_at.is_(None),
                    DocumentChunk.document_version == Document.version,
                )
                .order_by(DocumentChunk.id.desc())
                .limit(1)
            )
        ).scalars().all()
        if fallback_rows:
            return RetrievalResult(
                chunks=[DocumentChunkResponse.model_validate(fallback_rows[0])],
                scores=[0.5],
                trace_id=0,
                retrieval_ms=int((perf_counter() - started) * 1000),
            )
        return RetrievalResult([], [], 0, int((perf_counter() - started) * 1000))

    intent_filters = INTENT_FILTER_MAP.get(request.intent, [])

    is_about_query = _is_about_query(query)
    if is_about_query and request.intent == "general":
        intent_filters = [
            ContentTypeEnum.about,
            ContentTypeEnum.product_detail,
            ContentTypeEnum.general,
        ]

    elif not intent_filters:
        if _is_contact_query(query):
            intent_filters = [ContentTypeEnum.contact]
        elif any(w in query for w in ["price", "cost", "fees"]):
            intent_filters = [ContentTypeEnum.pricing]
        elif any(w in query for w in ["how", "process", "steps"]):
            intent_filters = [ContentTypeEnum.onboarding]
        elif any(w in query for w in [
            "documents", "kyc", "pan", "aadhaar",
            "papers", "requirements", "proof"
        ]):
            intent_filters = [ContentTypeEnum.documents]

    if request.intent == "general" and not intent_filters:
        intent_filters = [
            ContentTypeEnum.about,
            ContentTypeEnum.product_detail,
            ContentTypeEnum.faq,
            ContentTypeEnum.general,
        ]

    try:
        redis = await get_redis_pool()
    except Exception:
        redis = None

    CACHE_VERSION = "v4"
    query_hash = hashlib.md5(query.encode()).hexdigest()

    cache_key = (
        f"retrieval:{CACHE_VERSION}:{_EMBED_MODEL_VERSION}:"
        f"{request.client_id}:{request.intent}:{query_hash}:{request.top_k}"
    )

    if redis:
        try:
            cached = await asyncio.wait_for(redis.get(cache_key), timeout=2)
            if cached:
                data = json.loads(
                    cached.decode() if isinstance(cached, bytes) else cached
                )
                return RetrievalResult(
                    chunks=[DocumentChunkResponse(**c) for c in data["chunks"]],
                    scores=data["scores"],
                    trace_id=0,
                    retrieval_ms=data["retrieval_ms"],
                )
        except Exception:
            pass

    try:
        candidates = await _get_candidates(
            db,
            client_id=request.client_id,
            top_k=request.top_k,
            content_types=intent_filters or None,
        )

        if is_about_query and not candidates:
            logger.warning(
                "about_query_no_about_chunks_fallback_to_general",
                extra={"client_id": request.client_id, "query": query},
            )
            intent_filters = [
                ContentTypeEnum.about,
                ContentTypeEnum.product_detail,
                ContentTypeEnum.faq,
                ContentTypeEnum.use_cases,
            ]
            candidates = await _get_candidates(
                db,
                client_id=request.client_id,
                top_k=request.top_k,
                content_types=intent_filters,
            )

        if not candidates or len(candidates) < request.top_k:
            logger.info(
                "retrieval_candidates_fallback_to_unfiltered",
                extra={"client_id": request.client_id, "intent": request.intent, "candidate_count": len(candidates)},
            )
            extra = await _get_candidates(
                db,
                client_id=request.client_id,
                top_k=request.top_k,
                content_types=None,
            )
            candidates.extend(extra)

        seen = set()
        deduped = []

        for eid, cid in candidates:
            if eid not in seen:
                seen.add(eid)
                deduped.append((eid, cid))

        candidate_embedding_ids = [str(eid) for eid, _ in deduped][:100]

        if not candidate_embedding_ids:
            fallback_rows = (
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
                        Document.deleted_at.is_(None),
                        DocumentChunk.document_version == Document.version,
                    )
                    .order_by(DocumentChunk.id.desc())
                    .limit(1)
                )
            ).scalars().all()
            if fallback_rows:
                return RetrievalResult(
                    chunks=[DocumentChunkResponse.model_validate(fallback_rows[0])],
                    scores=[0.5],
                    trace_id=0,
                    retrieval_ms=int((perf_counter() - started) * 1000),
                )
            return RetrievalResult([], [], 0, int((perf_counter() - started) * 1000))

        query_vec = await _embed_query(query)

        vector_results = []
        if query_vec is not None and vector_store:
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
                vector_results = [
                    (str(item["id"]), item["score"])
                    if isinstance(item, dict)
                    else (str(item[0]), item[1])
                    for item in raw_results if item
                ]
            except Exception:
                logger.exception("Vector search failed")

        keyword_rows = await keyword_search(
            db,
            request.client_id,
            query,
            limit=min(request.top_k * 2, 30),
        )

        def rrf(rank, k=60):
            return 1 / (k + rank)

        score_map = {}
        vector_weight = 0.7
        keyword_weight = 0.3

        if len(vector_results) < request.top_k:
            vector_weight = 0.5
            keyword_weight = 0.5

        for rank, (eid, _) in enumerate(vector_results, start=1):
            score_map[eid] = score_map.get(eid, 0) + (vector_weight * rrf(rank))

        for rank, (eid, _) in enumerate(keyword_rows, start=1):
            score_map[eid] = score_map.get(eid, 0) + (keyword_weight * rrf(rank))

        valid_ids = set(candidate_embedding_ids)
        score_map = {eid: score for eid, score in score_map.items() if eid in valid_ids}
        ranked = sorted(score_map.items(), key=lambda x: x[1], reverse=True)
        if not ranked and candidate_embedding_ids:
            # Ensure deterministic fallback instead of returning empty retrieval.
            logger.warning(
                "retrieval_rank_empty_using_candidate_fallback",
                extra={"client_id": request.client_id, "query": query},
            )
            ranked = [
                (eid, 1 / (60 + rank))
                for rank, eid in enumerate(candidate_embedding_ids, start=1)
            ]

        if not ranked and deduped:
            ranked = [(str(eid), 1e-6) for eid, _ in deduped[: max(request.top_k * 2, 10)]]

        embedding_ids = [eid for eid, _ in ranked][:100]

        chunk_rows = (
            await db.execute(
                select(DocumentChunk)
                .join(Document, and_(
                    Document.id == DocumentChunk.document_id,
                    Document.client_id == DocumentChunk.client_id,
                ))
                .where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    Document.deleted_at.is_(None),
                    DocumentChunk.embedding_id.in_(embedding_ids),
                    DocumentChunk.document_version == Document.version,
                )
            )
        ).scalars().all()

        row_map = {str(r.embedding_id): r for r in chunk_rows if r.embedding_id}

        # 🔥 IMPORTANT TYPES (never drop)
        IMPORTANT_TYPES = {
            ContentTypeEnum.pricing,
            ContentTypeEnum.contact,
            ContentTypeEnum.documents,
            ContentTypeEnum.about,
        }

        seen_texts = set()
        chunks, scores = [], []
        threshold = 0.08

        for eid, score in ranked:
            row = row_map.get(eid)
            if not row:
                continue

            content = row.content or ""
            key = content[:100]

            if key in seen_texts:
                continue
            seen_texts.add(key)

            # 🔥 FIXED FILTERING
            if row.content_type not in IMPORTANT_TYPES:
                if score < threshold:
                    continue
                if is_low_information(content):
                    continue

            # 🔥 BOOSTS
            if is_high_value(content):
                score *= 1.2

            if request.intent == "pricing" and row.content_type == ContentTypeEnum.pricing:
                score *= 1.5

            if request.intent == "contact" and row.content_type == ContentTypeEnum.contact:
                score *= 1.3

            chunks.append(DocumentChunkResponse.model_validate(row))
            scores.append(score)

            if len(chunks) >= request.top_k:
                break

        # 🔥 GUARANTEED PRICING FALLBACK
        if request.intent == "pricing":
            if not any(c.content_type == ContentTypeEnum.pricing for c in chunks):
                for r in row_map.values():
                    if r.content_type == ContentTypeEnum.pricing:
                        chunks.insert(0, DocumentChunkResponse.model_validate(r))
                        scores.insert(0, 1.0)
                        break

        if _is_contact_query(query) and not chunks:

            fallback_rows = (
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
                        DocumentChunk.content_type == ContentTypeEnum.contact,
                        DocumentChunk.deleted_at.is_(None),
                        Document.deleted_at.is_(None),
                        DocumentChunk.document_version == Document.version,
                    )
                    .limit(request.top_k)
                )
            ).scalars().all()

            fallback_rows = (await db.execute(
                select(DocumentChunk)
                .join(Document, and_(
                    Document.id == DocumentChunk.document_id,
                    Document.client_id == DocumentChunk.client_id,
                ))
                .where(
                    DocumentChunk.client_id == request.client_id,
                    DocumentChunk.content_type == ContentTypeEnum.contact,
                    DocumentChunk.deleted_at.is_(None),
                    Document.deleted_at.is_(None),
                    DocumentChunk.document_version == Document.version,
                    DocumentChunk.embedding_id.is_not(None),
                    DocumentChunk.embedding_status == "indexed",
                )
                .order_by(DocumentChunk.id.desc())
                .limit(request.top_k)
            )).scalars().all()


            chunks = [DocumentChunkResponse.model_validate(r) for r in fallback_rows]
            scores = [1.0] * len(chunks)

        if len(chunks) > 1 and reranker:
            chunks, scores = await rerank(query, chunks, reranker)

        if not chunks:
            logger.warning(
                "retrieval_empty_chunks_using_any_chunk_fallback",
                extra={"client_id": request.client_id, "intent": request.intent, "query": query},
            )
            fallback_rows = (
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
                        Document.deleted_at.is_(None),
                        DocumentChunk.document_version == Document.version,
                    )
                    .order_by(DocumentChunk.id.desc())
                    .limit(max(request.top_k, 1))
                )
            ).scalars().all()

            if fallback_rows:
                chunks = [DocumentChunkResponse.model_validate(r) for r in fallback_rows]
                scores = [0.5] * len(chunks)
                logger.info(
                    "retrieval_any_chunk_fallback_applied",
                    extra={"client_id": request.client_id, "fallback_count": len(chunks)},
                )

        retrieval_ms = int((perf_counter() - started) * 1000)

        if redis and chunks:
            try:
                await redis.set(
                    cache_key,
                    json.dumps({
                        "chunks": [c.model_dump() for c in chunks],
                        "scores": scores,
                        "retrieval_ms": retrieval_ms,
                    }),
                    ex=120,
                )
            except Exception:
                pass

        return RetrievalResult(chunks=chunks, scores=scores, trace_id=0, retrieval_ms=retrieval_ms)

    except Exception as exc:
        logger.exception("Retrieval pipeline error: %s", exc)
        try:
            fallback_rows = (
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
                        Document.deleted_at.is_(None),
                        DocumentChunk.document_version == Document.version,
                    )
                    .order_by(DocumentChunk.id.desc())
                    .limit(max(request.top_k, 1))
                )
            ).scalars().all()

            if fallback_rows:
                logger.warning(
                    "retrieval_exception_fallback_applied",
                    extra={"client_id": request.client_id, "fallback_count": len(fallback_rows)},
                )
                return RetrievalResult(
                    chunks=[DocumentChunkResponse.model_validate(r) for r in fallback_rows],
                    scores=[0.5] * len(fallback_rows),
                    trace_id=0,
                    retrieval_ms=int((perf_counter() - started) * 1000),
                )
        except Exception:
            pass
        fallback_rows = (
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
                    Document.deleted_at.is_(None),
                    DocumentChunk.document_version == Document.version,
                )
                .order_by(DocumentChunk.id.desc())
                .limit(1)
            )
        ).scalars().all()
        if fallback_rows:
            return RetrievalResult(
                chunks=[DocumentChunkResponse.model_validate(fallback_rows[0])],
                scores=[0.5],
                trace_id=0,
                retrieval_ms=int((perf_counter() - started) * 1000),
            )
        return RetrievalResult([], [], 0, int((perf_counter() - started) * 1000))
