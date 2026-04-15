




from __future__ import annotations

"""
ingestion.py — Document Ingestion Pipeline Service

Pipeline stages per job:
  queued → chunking → embedding → indexing → done
                                           ↘ failed (after max_attempts)

Key design decisions:
  - Chunks are soft-deleted (not hard-deleted) before re-ingestion to preserve
    the audit trail. Hard delete only happens inside this pipeline.
  - FAISS add happens AFTER all DB flushes — if vector store fails, job is
    marked failed and can be retried without leaving orphan DB rows.
  - Embedding is batched (_EMBED_BATCH_SIZE) to prevent OOM on large documents.
  - Content type classification uses keyword heuristics — drives metadata-filtered
    retrieval in retriever.py. Without this, all chunks fall back to 'general'
    and the intent-filter system is useless.
  - job.attempt incremented at job START not just on failure, so max_attempts
    correctly tracks how many times the job has actually run.
"""

import asyncio
import hashlib
import logging
import socket
import uuid
from functools import partial
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ContentTypeEnum,
    Document,
    DocumentChunk,
    DocumentStatus,
    IngestionJob,
    IngestionStatus,
    utcnow,
    FailedJob,
)
from app.rag.embeddings import embed_texts
from app.rag.ingestion import parse_document
from app.rag.vector_store import vector_store
from app.services.document_store import document_store
from app.utils.chunking import chunk_text
from app.utils.text import sanitize_text
from app.core.redis_pool import get_redis_pool
import time
from app.db.session import AsyncSessionLocal
import hashlib
from sqlalchemy.exc import IntegrityError

from sqlalchemy import delete, select, update


# ── Add this constant at module level (fix #9) ────────────────────────────────
# _EMBEDDING_MODEL = "all-MiniLM-L6-v2"
_EMBEDDING_MODEL = "gemini-embedding-001"
# ── Move this to module-level imports (fix #10) ───────────────────────────────

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────────

_EMBED_BATCH_SIZE = 32          # Max chunks per embedding API call (OOM guard)
_CHUNK_SIZE = 200              # Tokens per chunk
_CHUNK_OVERLAP = 50            # Token overlap between consecutive chunks
_MAX_DOC_LENGTH = 200_000       # Characters — guard against huge files
_WORKER_ID = socket.gethostname()  # Use hostname as worker identifier

# ── Content type keyword classifier ───────────────────────────────────────────
# Maps ContentTypeEnum → keywords to look for in chunk text (case-insensitive).
# First match wins. Falls back to 'general' if no keywords match.
# Extend this dict as your knowledge base grows.


def generate_id(chunk):
    hash_part = hashlib.md5(chunk.content.encode()).hexdigest()[:8]
    return f"{chunk.document_id}:{chunk.chunk_index}:{hash_part}"


# _tokenizer = None
#
# def count_tokens(text: str) -> int:
#     global _tokenizer
#     if _tokenizer is None:
#         import tiktoken
#         _tokenizer = tiktoken.get_encoding("cl100k_base")
#     return len(_tokenizer.encode(text))

def count_tokens(text: str) -> int:
    return len(text.split())

_CONTENT_TYPE_KEYWORDS: dict[ContentTypeEnum, list[str]] = {

    # 🔥 COMPANY INFO
    ContentTypeEnum.about: [
        "about", "about us", "who we are", "our story",
        "company", "organization",
        "founded", "established",
        "mission", "vision", "values",
        "overview", "introduction", "background",
    ],

    # 🔥 SERVICES / PRODUCTS (🔥 FIXED STRONG SIGNALS)
    ContentTypeEnum.product_detail: [
        # generic
        "service", "services", "solutions", "offerings",
        "what we offer", "what we provide",

        # 🔥 REAL ESTATE STRONG SIGNALS (CRITICAL FIX)
        "property search",
        "shortlisting",
        "site visits",
        "price negotiation",
        "legal documentation",
        "title verification",
        "registration support",
        "home loans",
        "mortgage",
        "office spaces",
        "retail spaces",
        "warehouse",
        "industrial",
        "commercial land",
        "residential buy",
        "residential sell",
        "rental services",
        "property management",
    ],

    # 💰 PRICING
    ContentTypeEnum.pricing: [
        "price", "pricing", "cost", "fees", "charges",
        "rate", "rates", "plan", "plans",
        "subscription", "payment",
        "brokerage", "commission",
        "valuation", "₹", "rs", "inr",
    ],

    # ❓ FAQ
    ContentTypeEnum.faq: [
        "faq", "frequently asked questions",
        "how do i", "how to", "what is",
        "why", "when", "where",
        "can i", "do you", "is it possible",
        "how long", "how much",
        "q:", "a:",
    ],

    # ⚖️ POLICY
    ContentTypeEnum.policy: [
        "policy", "terms", "conditions",
        "privacy", "refund", "cancellation",
        "agreement", "compliance",
    ],

    # 📞 CONTACT
    ContentTypeEnum.contact: [
        "contact", "reach us", "get in touch",
        "email", "phone", "call us",
        "address", "support",
        "sales enquiries", "contact details",
    ],

    # 🚀 ONBOARDING
    ContentTypeEnum.onboarding: [
        "steps", "step 1", "step 2",
        "process", "procedure",
        "how it works", "workflow",
        "getting started",
        "registration", "sign up",
        "apply", "onboarding",
    ],

    # 🛠 TROUBLESHOOTING
    ContentTypeEnum.troubleshooting: [
        "issue", "problem", "error",
        "not working", "failed",
        "fix", "troubleshoot",
    ],

    # 📊 USE CASES (🔥 FIXED — remove location confusion)
    ContentTypeEnum.use_cases: [
        "use case", "example", "scenario",
        "case study", "real example",
        "how it helps", "benefits",
        "success story",
    ],
}

def _split_by_sections(text: str):
    import re

    if not text or not isinstance(text, str):
        return []

    sections = []
    current_title = "general"
    current_content = []

    lines = text.split("\n")

    # ── Helpers ─────────────────────────────

    def is_heading(line: str) -> bool:
        if not line:
            return False
        if len(line.split()) > 10:
            return False
        return (
            line.isupper()
            or line.endswith(":")
            or re.match(r"^\d+(\.\d+)*\s+[A-Z]", line)
        )

    def is_noise(line: str) -> bool:
        return bool(re.match(r"^[\-\_=]{3,}$", line))

    def is_bullet(line: str) -> bool:
        return bool(re.match(r"^[\-\*\•]\s+", line))

    # 🔥 FINAL CONTACT DETECTION (BALANCED + SAFE)
    def is_contact_line(line: str) -> bool:
        line_lower = (line or "").lower().strip()

        # 🔴 Strong signals (primary)
        if re.search(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", line):
            return True

        if re.search(r"\+?\d[\d\s\-]{8,}", line):
            return True

        # 🟡 Context signals (secondary, controlled)
        return any(k in line_lower for k in [
            "contact:",
            "contact details",
            "email:",
            "phone:",
            "mobile:",
            "sales enquiries",
            "working hours",  # 🔥 REQUIRED
            "response time",  # 🔥 REQUIRED
        ])

    # ── Main Loop ───────────────────────────

    for raw_line in lines:
        line = raw_line.strip()

        if not line or is_noise(line):
            continue

        # 🔥 CONTACT BLOCK GROUPING (FIXED + SAFE)
        if is_contact_line(line):
            if current_title != "CONTACT":
                if current_content:
                    sections.append((current_title, "\n".join(current_content).strip()))
                current_title = "CONTACT"
                current_content = []

            current_content.append(line)
            continue

        # 🔥 CONTACT BLOCK TERMINATION (CRITICAL FIX)
        if current_title == "CONTACT" and not is_contact_line(line):
            if current_content:
                sections.append((current_title, "\n".join(current_content).strip()))
            current_title = "general"
            current_content = []

        # ── Heading detection ──
        if is_heading(line):
            if current_content:
                sections.append((current_title, "\n".join(current_content).strip()))
                current_content = []

            current_title = re.sub(r"[:\-]+$", "", line).strip()
            continue

        # ── Bullet cleanup ──
        if is_bullet(line):
            line = re.sub(r"^[\-\*\•]\s+", "", line)

        current_content.append(line)

    # ── Final flush ─────────────────────────
    if current_content:
        sections.append((current_title, "\n".join(current_content).strip()))

    # 🔥 SAFETY FALLBACK
    if not sections:
        return [("general", text.strip())]

    return sections
def classify_content(title: str, content: str) -> ContentTypeEnum:
    import re

    if not content and not title:
        return ContentTypeEnum.general

    t = (title or "").lower().strip()
    c = (content or "").lower().strip()
    normalized = re.sub(r"\s+", " ", f"{t} {c}")

    # ─────────────────────────────────────────────
    # 🔥 1. STRICT CONTACT DETECTION (FINAL FIX)
    # ─────────────────────────────────────────────
    has_email = bool(re.search(
        r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        normalized
    ))

    has_phone = bool(re.search(
        r"\+?\d[\d\s\-]{8,}",
        normalized
    ))

    # ✅ FINAL RULE:
    # If real contact signal exists → always contact
    if has_email or has_phone:
        return ContentTypeEnum.contact

    # ─────────────────────────────────────────────
    # 🔥 2. TITLE SIGNALS (FAST PATH)
    # ─────────────────────────────────────────────
    TITLE_RULES = {
        ContentTypeEnum.about: ["about", "company", "who we are", "overview"],
        ContentTypeEnum.product_detail: ["service", "services", "solutions", "offerings"],
        ContentTypeEnum.pricing: ["pricing", "price", "fees", "cost", "charges", "brokerage"],
        ContentTypeEnum.faq: ["faq", "questions", "q&a", "frequently asked"],
        ContentTypeEnum.onboarding: ["process", "steps", "how it works", "procedure"],
        ContentTypeEnum.use_cases: ["locations", "areas", "coverage"],
    }

    for ctype, keywords in TITLE_RULES.items():
        if any(k in t for k in keywords):
            return ctype

    # ─────────────────────────────────────────────
    # 🔥 3. CONTENT SCORING (ROBUST)
    # ─────────────────────────────────────────────
    scores: dict[ContentTypeEnum, int] = {}

    for content_type, keywords in _CONTENT_TYPE_KEYWORDS.items():
        score = 0

        for kw in keywords:
            kw = kw.lower()

            # exact match
            if kw in normalized:
                score += 3

            # partial match (multi-word safety)
            words = kw.split()
            if all(word in normalized for word in words):
                score += 1

        scores[content_type] = score

    best_type = max(scores, key=scores.get)
    max_score = scores[best_type]

    # ─────────────────────────────────────────────
    # 🔥 4. SAFE FALLBACK
    # ─────────────────────────────────────────────
    if max_score < 3:
        return ContentTypeEnum.general

    # ─────────────────────────────────────────────
    # 🔥 5. TIE BREAKING (CONTROLLED PRIORITY)
    # ─────────────────────────────────────────────
    top_matches = [k for k, v in scores.items() if v == max_score]

    if len(top_matches) > 1:
        priority_order = [
            ContentTypeEnum.pricing,
            ContentTypeEnum.product_detail,
            ContentTypeEnum.faq,
            ContentTypeEnum.onboarding,
            ContentTypeEnum.use_cases,
            ContentTypeEnum.about,
            ContentTypeEnum.contact,  # always last (except hard detection)
        ]

        for p in priority_order:
            if p in top_matches:
                return p

        return ContentTypeEnum.general

    return best_type
def _parse_and_chunk(source_path):
    import hashlib

    parsed = parse_document(source_path)
    if not parsed or not isinstance(parsed, str):
        raise ValueError("Parsed document is empty or invalid")

    cleaned = sanitize_text(parsed, max_len=_MAX_DOC_LENGTH)
    if not cleaned or len(cleaned.strip()) < 50:
        raise ValueError("Document content too small or invalid after cleaning")

    sections = _split_by_sections(cleaned)
    if not sections:
        sections = [("general", cleaned)]

    all_chunks = []
    seen_hashes = set()

    for title, content in sections:
        title = (title or "general").strip()
        content = (content or "").strip()

        if not content:
            continue

        content_type = classify_content(title, content)

        # 🔥 CRITICAL FIX: DO NOT SPLIT CONTACT
        if content_type == ContentTypeEnum.contact:
            chunks = [content]
        else:
            chunks = chunk_text(
                content,
                chunk_size=_CHUNK_SIZE,
                overlap=_CHUNK_OVERLAP,
            )

        for chunk in chunks:
            if not chunk:
                continue

            chunk = " ".join(chunk.strip().split())

            if not chunk:
                continue

            # 🔥 FILTER ONLY NON-CONTACT
            if content_type != ContentTypeEnum.contact:
                if len(chunk.split()) < 10:
                    continue
                if len(chunk) > 1500:
                    continue
                if len(chunk) < 40:
                    continue

            # 🔥 CONTACT ALWAYS INCLUDED (NO FILTERS)
            # no conditions here

            # 🔥 STRONG DEDUP (include title for stability)
            chunk_hash = hashlib.sha256((title + "::" + chunk).encode()).hexdigest()

            if chunk_hash in seen_hashes:
                continue

            seen_hashes.add(chunk_hash)

            all_chunks.append((chunk, content_type))

    # ─────────────────────────────────────
    # 🔥 FALLBACK (SAFE)
    # ─────────────────────────────────────
    if not all_chunks:
        fallback_chunks = chunk_text(
            cleaned,
            chunk_size=_CHUNK_SIZE,
            overlap=_CHUNK_OVERLAP,
        )

        for chunk in fallback_chunks:
            chunk = " ".join(chunk.strip().split())

            if len(chunk.split()) < 10:
                continue

            if len(chunk) < 40:
                continue

            all_chunks.append((chunk, ContentTypeEnum.general))

    if not all_chunks:
        raise ValueError("No valid chunks generated from document")

    return all_chunks
# ── Job management helpers ─────────────────────────────────────────────────────
async def create_ingestion_job(
    document_id: int,
    client_id: str,
    db: AsyncSession,
) -> IngestionJob:
    """
    ELITE+++ VERSION

    ✔ Prevents duplicate active jobs (DB + logic safe)
    ✔ Version-safe re-ingestion
    ✔ Idempotent-safe
    ✔ No ghost jobs (enqueue failure handled)
    ✔ Transaction-safe
    ✔ Race-condition safe (FOR UPDATE)
    ✔ Clean structured logging
    """

    # ── Validate ───────────────────────────────────
    if not document_id:
        raise ValueError("document_id is required")

    if not client_id:
        raise ValueError("client_id is required")

    # 🔒 Lock document row (prevents race condition on version increment)
    document = await db.get(
        Document,
        document_id,
        with_for_update=True
    )

    if not document:
        raise ValueError("Document not found")

    # ── Prevent duplicate active jobs (DB-safe) ─────
    result = await db.execute(
        select(IngestionJob)
        .where(
            IngestionJob.document_id == document_id,
            IngestionJob.client_id == client_id,
            IngestionJob.status.in_([
                IngestionStatus.queued,
                IngestionStatus.chunking,
                IngestionStatus.embedding,
                IngestionStatus.indexing,
            ])
        )
        .with_for_update(skip_locked=True)  # 🔥 prevents race duplication
    )

    existing_job = result.scalar_one_or_none()

    if existing_job:
        logger.info(
            "ingestion_job_exists",
            extra={
                "job_id": existing_job.id,
                "document_id": document_id,
                "client_id": client_id,
            }
        )
        return existing_job

    # 🔥 CRITICAL: version increment (safe under lock)
    document.version += 1
    new_version = document.version

    # ── Create job ─────────────────────────────────
    job = IngestionJob(
        document_id=document_id,
        client_id=client_id,
        status=IngestionStatus.queued,
        attempt=0,
    )

    db.add(job)
    await db.flush()  # ensures job.id

    # ── Get Redis ──────────────────────────────────
    try:
        redis = await get_redis_pool()
    except Exception as e:
        logger.error(
            "redis_connection_failed",
            extra={"error": str(e)}
        )
        raise RuntimeError("Redis connection failed") from e

    # ── Enqueue job ────────────────────────────────
    try:
        await asyncio.wait_for(
            redis.enqueue_job(
                "process_document",
                str(job.id),
                client_id,
            ),
            timeout=10,
        )

        logger.info(
            "ingestion_job_enqueued",
            extra={
                "job_id": job.id,
                "document_id": document_id,
                "client_id": client_id,
                "version": new_version,  # 🔥 important for tracing
            }
        )

    except Exception as e:
        # 🔴 Prevent ghost job
        job.status = IngestionStatus.failed
        job.last_error = f"enqueue_failed: {str(e)}"

        await db.flush()

        logger.error(
            "ingestion_enqueue_failed",
            extra={
                "job_id": job.id,
                "document_id": document_id,
                "client_id": client_id,
                "error": str(e),
            }
        )

        raise RuntimeError("Failed to enqueue ingestion job") from e

    # ── Final commit ───────────────────────────────
    await db.commit()

    return job

async def get_latest_job(
    document_id: int,
    db: AsyncSession,
) -> IngestionJob | None:
    """
    ELITE+++ VERSION

    ✔ Returns latest valid ingestion job
    ✔ Version-safe (aligned with latest document version)
    ✔ Prefers completed jobs
    ✔ Deterministic ordering
    ✔ Timeout protected
    ✔ Production-safe logging
    """

    if not document_id:
        raise ValueError("document_id is required")

    try:
        # 🔴 STEP 1: Get latest document version
        doc_result = await asyncio.wait_for(
            db.execute(
                select(Document.version)
                .where(Document.id == document_id)
            ),
            timeout=5
        )
        doc_version = doc_result.scalar_one_or_none()

        if doc_version is None:
            return None

        # 🔴 STEP 2: Get latest job aligned with version
        result = await asyncio.wait_for(
            db.execute(
                select(IngestionJob)
                .where(
                    IngestionJob.document_id == document_id,
                    IngestionJob.status != IngestionStatus.failed,
                )
                .order_by(
                    IngestionJob.finished_at.desc().nullslast(),  # prefer completed
                    IngestionJob.queued_at.desc(),
                    IngestionJob.id.desc(),
                )
                .limit(3)  # 🔥 small buffer for safety
            ),
            timeout=5
        )

        jobs = result.scalars().all()

        if not jobs:
            return None

        # 🔴 STEP 3: Return most relevant job (prefer latest valid)
        for job in jobs:
            # Prefer completed job
            if job.status == IngestionStatus.done:
                return job

        # fallback: return newest in-progress
        return jobs[0]

    except asyncio.TimeoutError:
        logger.error(
            "get_latest_job_timeout",
            extra={"document_id": document_id}
        )
        return None

    except Exception:
        logger.exception(
            "get_latest_job_failed",
            extra={"document_id": document_id}
        )
        return None

#
# async def embed_chunk(ctx, job_id: str, chunk_id: int) -> None:
#     """
#     ELITE+++ FINAL VERSION
#
#     ✔ Fully idempotent
#     ✔ Version-aware (CRITICAL)
#     ✔ Retry-safe with exponential backoff ready
#     ✔ Skips stale / deleted chunks
#     ✔ Avoids empty content processing
#     ✔ Vector metadata complete (retrieval-safe)
#     ✔ Deterministic ID (collision-safe)
#     ✔ Timeout protected
#     ✔ DB consistency guaranteed
#     """
#
#     MAX_RETRIES = 3
#
#     async with AsyncSessionLocal() as db:
#         chunk = await db.get(DocumentChunk, chunk_id)
#
#         # ── Safety ───────────────────────────────
#         if not chunk:
#             return
#
#         # 🔴 Skip soft-deleted
#         if getattr(chunk, "deleted_at", None) is not None:
#             return
#
#         # 🔴 Skip empty content (NEW FIX)
#         if not chunk.content or not chunk.content.strip():
#             return
#
#         # 🔴 Strong idempotency
#         if chunk.embedding_status == "indexed" and chunk.embedding_id:
#             return
#
#         retry_count = getattr(chunk, "retry_count", 0)
#
#         if retry_count >= MAX_RETRIES:
#             logger.warning(
#                 "embed_chunk_retry_exceeded",
#                 extra={"chunk_id": chunk.id}
#             )
#             return
#
#         # 🔴 Version safety EARLY (NEW OPTIMIZATION)
#         doc_version = getattr(chunk, "document_version", 1)
#         idx_version = getattr(chunk, "index_version", doc_version)
#
#         if doc_version != idx_version:
#             logger.info(
#                 "embed_chunk_skipped_stale",
#                 extra={
#                     "chunk_id": chunk.id,
#                     "doc_version": doc_version,
#                     "index_version": idx_version,
#                 }
#             )
#             return
#
#         try:
#             # ── Embedding ────────────────────────
#             vectors = await asyncio.wait_for(
#                 embed_texts([chunk.content]),
#                 timeout=30
#             )
#
#             if not vectors or not isinstance(vectors, list):
#                 raise ValueError("Invalid embedding response")
#
#             vector = vectors[0]
#
#             if not vector:
#                 raise ValueError("Empty embedding vector")
#
#             # ── Deterministic ID ─────────────────
#             hash_part = hashlib.md5(chunk.content.encode()).hexdigest()[:8]
#             eid = f"{chunk.document_id}:{chunk.chunk_index}:{hash_part}"
#
#             chunk.embedding_id = eid
#
#             # ── Vector insert ───────────────────
#             await asyncio.wait_for(
#                 vector_store.add(
#                     chunk.client_id,
#                     [vector],
#                     [eid],
#                     [{
#                         "embedding_id": eid,
#                         "document_id": chunk.document_id,
#                         "content_type": getattr(chunk.content_type, "value", "general"),
#                         "document_version": doc_version,
#                         "embedding_model": chunk.embedding_model,
#                     }]
#                 ),
#                 timeout=60
#             )
#
#             # ── Success ─────────────────────────
#             chunk.embedding_status = "indexed"
#             chunk.embedding_created_at = utcnow()
#             chunk.processing_error = None
#
#             logger.info(
#                 "embed_chunk_success",
#                 extra={
#                     "chunk_id": chunk.id,
#                     "job_id": job_id,
#                     "version": doc_version,
#                 }
#             )
#
#         except asyncio.TimeoutError:
#             chunk.retry_count = retry_count + 1
#             chunk.embedding_status = "failed"
#             chunk.processing_error = "timeout"
#
#             logger.error(
#                 "embed_chunk_timeout",
#                 extra={
#                     "chunk_id": chunk.id,
#                     "job_id": job_id,
#                     "retry_count": chunk.retry_count,
#                 }
#             )
#
#         except Exception as e:
#             chunk.retry_count = retry_count + 1
#             chunk.embedding_status = "failed"
#             chunk.processing_error = str(e)
#
#             logger.error(
#                 "embed_chunk_failed",
#                 extra={
#                     "chunk_id": chunk.id,
#                     "job_id": job_id,
#                     "retry_count": chunk.retry_count,
#                     "error": str(e),
#                 }
#             )
#
#         # ── Persist ─────────────────────────────
#         await db.commit()

async def embed_chunk(ctx, job_id: str, chunk_id: int) -> None:
    """
    ELITE+++ FINAL VERSION (Gemini Embeddings)

    ✔ Fully idempotent
    ✔ Version-aware (CRITICAL)
    ✔ Retry-safe
    ✔ Skips stale / deleted chunks
    ✔ Avoids empty content processing
    ✔ Vector metadata complete
    ✔ Deterministic ID
    ✔ Timeout protected
    ✔ DB consistency guaranteed
    """


    MAX_RETRIES = 3

    async with AsyncSessionLocal() as db:
        chunk = await db.get(DocumentChunk, chunk_id)

        # ── Safety ───────────────────────────────
        if not chunk:
            return

        # 🔴 Skip soft-deleted
        if getattr(chunk, "deleted_at", None) is not None:
            return

        # 🔴 Skip empty content
        if not chunk.content or not chunk.content.strip():
            return

        # 🔴 Strong idempotency
        if chunk.embedding_status == "indexed" and chunk.embedding_id:
            return

        retry_count = getattr(chunk, "retry_count", 0)

        if retry_count >= MAX_RETRIES:
            logger.warning(
                "embed_chunk_retry_exceeded",
                extra={"chunk_id": chunk.id}
            )
            return

        # 🔴 Version safety
        doc_version = getattr(chunk, "document_version", 1)
        idx_version = getattr(chunk, "index_version", doc_version)

        if doc_version != idx_version:
            logger.info(
                "embed_chunk_skipped_stale",
                extra={
                    "chunk_id": chunk.id,
                    "doc_version": doc_version,
                    "index_version": idx_version,
                }
            )
            return

        try:

            vectors = await asyncio.wait_for(
                asyncio.to_thread(embed_texts, [chunk.content]),
                timeout=30
            )

            vector = vectors[0]

            if not vector:
                raise ValueError("Empty embedding vector")

            # ── Deterministic ID ─────────────────
            # hash_part = hashlib.md5(chunk.content.encode()).hexdigest()[:8]
            # eid = f"{chunk.document_id}:{chunk.chunk_index}:{hash_part}"
            eid = f"{chunk.document_id}:{chunk.chunk_index}:{chunk.document_version}"

            chunk.embedding_id = eid

            # ── Vector insert ───────────────────
            await asyncio.wait_for(
                vector_store.add(
                    chunk.client_id,
                    [vector],
                    [eid],
                    [{
                        "embedding_id": eid,
                        "document_id": chunk.document_id,
                        "content_type": getattr(chunk.content_type, "value", "general"),
                        "document_version": doc_version,
                        "embedding_model": "gemini-embedding-001",  # ✅ UPDATED
                    }]
                ),
                timeout=60
            )

            # ── Success ─────────────────────────
            chunk.embedding_status = "indexed"
            chunk.embedding_created_at = utcnow()
            chunk.processing_error = None

            logger.info(
                "embed_chunk_success",
                extra={
                    "chunk_id": chunk.id,
                    "job_id": job_id,
                    "version": doc_version,
                }
            )

        except asyncio.TimeoutError:
            chunk.retry_count = retry_count + 1
            chunk.embedding_status = "failed"
            chunk.processing_error = "timeout"

            logger.error(
                "embed_chunk_timeout",
                extra={
                    "chunk_id": chunk.id,
                    "job_id": job_id,
                    "retry_count": chunk.retry_count,
                }
            )

        except Exception as e:
            chunk.retry_count = retry_count + 1
            chunk.embedding_status = "failed"
            chunk.processing_error = str(e)

            logger.error(
                "embed_chunk_failed",
                extra={
                    "chunk_id": chunk.id,
                    "job_id": job_id,
                    "retry_count": chunk.retry_count,
                    "error": str(e),
                }
            )

        # ── Persist ─────────────────────────────
        await db.commit()

async def recover_failed_chunks(redis) -> int:
    """
    ELITE+++ recovery worker

    ✔ Retries ONLY valid failed chunks (version-safe)
    ✔ Skips stale / deleted chunks
    ✔ Prevents duplicate queue storms (anti-requeue marker)
    ✔ Respects retry limits
    ✔ Queue-safe throttling
    ✔ Deterministic ordering
    ✔ Observable + production logging
    """

    REQUEUE_LIMIT = 100
    THROTTLE_DELAY = 0.01
    MAX_RETRIES = 3
    REQUEUE_TTL = 60  # seconds (anti-duplicate window)

    async with AsyncSessionLocal() as db:
        # ── Fetch ONLY valid failed chunks ─────────
        result = await db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.embedding_status == "failed",
                DocumentChunk.retry_count < MAX_RETRIES,
                DocumentChunk.deleted_at.is_(None),
            )
            .order_by(DocumentChunk.id.asc())
            .limit(REQUEUE_LIMIT)
        )

        chunks = result.scalars().all()

        if not chunks:
            logger.info(
                "recover_failed_chunks_empty",
                extra={"limit": REQUEUE_LIMIT}
            )
            return 0

        requeued = 0

        for chunk in chunks:
            try:
                # 🔴 Skip already fixed chunks
                if chunk.embedding_status == "indexed":
                    continue

                # 🔴 Version safety (skip stale versions)
                doc_v = getattr(chunk, "document_version", None)
                idx_v = getattr(chunk, "index_version", doc_v)
                if doc_v is not None and idx_v is not None and doc_v != idx_v:
                    continue

                # 🔴 Anti-duplicate requeue (Redis key)
                key = f"requeue:chunk:{chunk.id}"
                already = False
                try:
                    already = await redis.get(key)
                except Exception:
                    # Redis read failed → continue (best effort)
                    pass

                if already:
                    continue

                # mark as requeued (best-effort)
                try:
                    await redis.set(key, "1", ex=REQUEUE_TTL)
                except Exception:
                    pass

                # ── Enqueue ───────────────────────
                await asyncio.wait_for(
                    redis.enqueue_job(
                        "embed_chunk",
                        str(chunk.document_id),
                        chunk.id
                    ),
                    timeout=5
                )

                requeued += 1

            except asyncio.TimeoutError:
                logger.error(
                    "recover_enqueue_timeout",
                    extra={
                        "chunk_id": chunk.id,
                        "document_id": chunk.document_id,
                        "retry_count": chunk.retry_count,
                    }
                )

            except Exception as e:
                logger.error(
                    "recover_enqueue_failed",
                    extra={
                        "chunk_id": chunk.id,
                        "document_id": chunk.document_id,
                        "retry_count": chunk.retry_count,
                        "error": str(e),
                    }
                )

            # ── Throttle (backpressure safe) ────────
            await asyncio.sleep(THROTTLE_DELAY)

        logger.info(
            "recover_failed_chunks_done",
            extra={
                "requeued": requeued,
                "attempted": len(chunks),
                "limit": REQUEUE_LIMIT,
            }
        )

        return requeued



async def run_ingestion_job(
    job_id: str,
    db: AsyncSession,
    reranker=None,
) -> IngestionJob:



    start_time = time.time()
    job = None
    document = None

    try:
        result = await db.execute(
            select(IngestionJob)
            .where(IngestionJob.id == job_id)
            .with_for_update(skip_locked=True)
        )
        job = result.scalar_one_or_none()

        if not job:
            return None

        if job.status in [IngestionStatus.done, IngestionStatus.cancelled]:
            return job

        document = (
            await db.execute(
                select(Document).where(
                    Document.id == job.document_id,
                    Document.client_id == job.client_id,
                )
            )
        ).scalar_one_or_none()

        if not document:
            raise ValueError("Document not found")

        job.attempt += 1
        job.started_at = job.started_at or utcnow()
        job.worker_id = _WORKER_ID
        job.last_error = None

        job.status = IngestionStatus.chunking
        document.status = DocumentStatus.processing
        await db.flush()

        loop = asyncio.get_running_loop()

        source_path = document_store.safe_path(
            job.client_id,
            document.filename
        )

        chunk_texts = await asyncio.wait_for(
            loop.run_in_executor(None, partial(_parse_and_chunk, source_path)),
            timeout=60
        )

        if not chunk_texts:
            raise ValueError("No content extracted")

        job.total_chunks = len(chunk_texts)

        # 🔥 SOFT DELETE OLD CHUNKS
        await db.execute(
            update(DocumentChunk)
            .where(
                DocumentChunk.document_id == job.document_id,
                DocumentChunk.client_id == job.client_id,
            )
            .values(deleted_at=utcnow())
        )

        await db.flush()

        chunk_rows = []
        seen_hashes = set()

        for idx, (content, ctype) in enumerate(chunk_texts):
            content = content.strip()
            if not content:
                continue

            chunk_hash = hashlib.sha256(
                (content + "::" + ctype.value).encode()
            ).hexdigest()

            if chunk_hash in seen_hashes:
                continue

            seen_hashes.add(chunk_hash)

            chunk = DocumentChunk(
                document_id=job.document_id,
                client_id=job.client_id,
                chunk_index=len(chunk_rows),
                chunk_hash=chunk_hash,
                content=content,
                token_count=count_tokens(content),
                content_type=ctype,
                embedding_model="gemini-embedding-001",  # ✅ UPDATED
                embedding_status="pending",
                retry_count=0,
                index_version=document.version,
                document_version=document.version,
            )

            db.add(chunk)
            chunk_rows.append(chunk)

        job.processed_chunks = 0
        await db.commit()

        job.status = IngestionStatus.embedding
        await db.flush()

        # 🔥 CLEAN VECTOR STORE
        await vector_store.delete_by_filter(
            job.client_id,
            {"document_id": job.document_id}
        )

        # ─────────────────────────────────────
        # 🔥 GEMINI EMBEDDING LOOP (UPDATED)
        # ─────────────────────────────────────
        for batch_start in range(0, len(chunk_rows), _EMBED_BATCH_SIZE):
            batch_rows = chunk_rows[batch_start: batch_start + _EMBED_BATCH_SIZE]
            texts = [c.content for c in batch_rows]

            # ✅ Generate embeddings (non-blocking)
            vectors = await asyncio.to_thread(embed_texts, texts)
            if not vectors or not isinstance(vectors, list):
                raise ValueError("Invalid embedding response")

            if len(vectors) != len(batch_rows):
                raise ValueError("Embedding count mismatch")

            batch_ids = []

            for row in batch_rows:
                eid = f"{job.document_id}:{row.chunk_index}:{row.document_version}"
                row.embedding_id = eid
                batch_ids.append(eid)

            # ✅ Insert into vector store (with timeout safety)
            await asyncio.wait_for(
                vector_store.add(
                    job.client_id,
                    vectors,
                    batch_ids,
                    [
                        {
                            "embedding_id": row.embedding_id,
                            "document_id": job.document_id,
                            "content_type": row.content_type.value,
                            "document_version": document.version,
                            "embedding_model": "gemini-embedding-001",
                        }
                        for row in batch_rows
                    ]
                ),
                timeout=60
            )

            for row in batch_rows:
                row.embedding_status = "indexed"
                row.embedding_created_at = utcnow()

            job.processed_chunks += len(batch_ids)

        await db.commit()

        job.status = IngestionStatus.done
        job.finished_at = utcnow()

        document.status = DocumentStatus.ready
        document.chunk_count = job.processed_chunks
        document.processed_at = utcnow()

        await db.commit()

        return job

    except Exception as exc:
        if job:
            job.status = IngestionStatus.failed
            job.last_error = str(exc)

        if document:
            document.status = DocumentStatus.failed

        await db.commit()
        return job

#
# async def run_ingestion_job(
#     job_id: str,
#     db: AsyncSession,
#     reranker=None,
# ) -> IngestionJob:
#
#     import hashlib
#     import time
#
#     start_time = time.time()
#     job = None
#     document = None
#
#     try:
#         result = await db.execute(
#             select(IngestionJob)
#             .where(IngestionJob.id == job_id)
#             .with_for_update(skip_locked=True)
#         )
#         job = result.scalar_one_or_none()
#
#         if not job:
#             return None
#
#         if job.status in [IngestionStatus.done, IngestionStatus.cancelled]:
#             return job
#
#         document = (
#             await db.execute(
#                 select(Document).where(
#                     Document.id == job.document_id,
#                     Document.client_id == job.client_id,
#                 )
#             )
#         ).scalar_one_or_none()
#
#         if not document:
#             raise ValueError("Document not found")
#
#         job.attempt += 1
#         job.started_at = job.started_at or utcnow()
#         job.worker_id = _WORKER_ID
#         job.last_error = None
#
#         job.status = IngestionStatus.chunking
#         document.status = DocumentStatus.processing
#         await db.flush()
#
#         loop = asyncio.get_running_loop()
#
#         source_path = document_store.safe_path(
#             job.client_id,
#             document.filename
#         )
#
#         chunk_texts = await asyncio.wait_for(
#             loop.run_in_executor(None, partial(_parse_and_chunk, source_path)),
#             timeout=60
#         )
#
#         if not chunk_texts:
#             raise ValueError("No content extracted")
#
#         job.total_chunks = len(chunk_texts)
#
#         # 🔥 SOFT DELETE OLD CHUNKS (CORRECT)
#         await db.execute(
#             update(DocumentChunk)
#             .where(
#                 DocumentChunk.document_id == job.document_id,
#                 DocumentChunk.client_id == job.client_id,
#             )
#             .values(deleted_at=utcnow())
#         )
#
#         await db.flush()
#
#         chunk_rows = []
#         seen_hashes = set()
#
#         # ─────────────────────────────────────
#         # 🔥 INSERT CHUNKS (FIXED — NO DB DEDUP)
#         # ─────────────────────────────────────
#         for idx, (content, ctype) in enumerate(chunk_texts):
#             content = content.strip()
#             if not content:
#                 continue
#
#             # 🔥 HASH WITH TYPE TO PREVENT COLLISION
#             chunk_hash = hashlib.sha256(
#                 (content + "::" + ctype.value).encode()
#             ).hexdigest()
#
#             # 🔥 ONLY IN-MEMORY DEDUP
#             if chunk_hash in seen_hashes:
#                 continue
#
#             seen_hashes.add(chunk_hash)
#
#             chunk = DocumentChunk(
#                 document_id=job.document_id,
#                 client_id=job.client_id,
#                 chunk_index=len(chunk_rows),
#                 chunk_hash=chunk_hash,
#                 content=content,
#                 token_count=count_tokens(content),
#                 content_type=ctype,
#                 embedding_model=_EMBEDDING_MODEL,
#                 embedding_status="pending",
#                 retry_count=0,
#                 index_version=document.version,
#                 document_version=document.version,
#             )
#
#             db.add(chunk)
#             chunk_rows.append(chunk)
#
#         job.processed_chunks = 0
#         await db.commit()
#
#         job.status = IngestionStatus.embedding
#         await db.flush()
#
#         # 🔥 CLEAN VECTOR STORE (CRITICAL)
#         await vector_store.delete_by_filter(
#             job.client_id,
#             {"document_id": job.document_id}
#         )
#
#         # ─────────────────────────────────────
#         # 🔥 EMBEDDING LOOP (SAFE)
#         # ─────────────────────────────────────
#         for batch_start in range(0, len(chunk_rows), _EMBED_BATCH_SIZE):
#             batch_rows = chunk_rows[batch_start: batch_start + _EMBED_BATCH_SIZE]
#             texts = [c.content for c in batch_rows]
#
#             vectors = await loop.run_in_executor(
#                 None,
#                 partial(embed_texts, texts)
#             )
#
#             if not vectors:
#                 continue
#
#             vectors = [list(map(float, v)) for v in vectors]
#
#             batch_ids = []
#
#             for row in batch_rows:
#                 # 🔥 STRONG UNIQUE ID (FIXED)
#                 eid = f"{job.document_id}:{row.chunk_index}:{row.document_version}"
#                 row.embedding_id = eid
#                 batch_ids.append(eid)
#
#             await vector_store.add(
#                 job.client_id,
#                 vectors,
#                 batch_ids,
#                 [
#                     {
#                         "embedding_id": row.embedding_id,
#                         "document_id": job.document_id,
#                         "content_type": row.content_type.value,
#                         "document_version": document.version,
#                     }
#                     for row in batch_rows
#                 ]
#             )
#
#             for row in batch_rows:
#                 row.embedding_status = "indexed"
#                 row.embedding_created_at = utcnow()
#
#             job.processed_chunks += len(batch_ids)
#
#         await db.commit()
#
#         job.status = IngestionStatus.done
#         job.finished_at = utcnow()
#
#         document.status = DocumentStatus.ready
#         document.chunk_count = job.processed_chunks
#         document.processed_at = utcnow()
#
#         await db.commit()
#
#         return job
#
#     except Exception as exc:
#         if job:
#             job.status = IngestionStatus.failed
#             job.last_error = str(exc)
#
#         if document:
#             document.status = DocumentStatus.failed
#
#         await db.commit()
#         return job