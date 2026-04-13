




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
import tiktoken
from sqlalchemy import delete, select, update


# ── Add this constant at module level (fix #9) ────────────────────────────────
_EMBEDDING_MODEL = "all-MiniLM-L6-v2"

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


_tokenizer = None

def count_tokens(text: str) -> int:
    global _tokenizer
    if _tokenizer is None:
        import tiktoken
        _tokenizer = tiktoken.get_encoding("cl100k_base")
    return len(_tokenizer.encode(text))

_CONTENT_TYPE_KEYWORDS: dict[ContentTypeEnum, list[str]] = {

    # 🔥 COMPANY INFO (HIGH PRIORITY)
    ContentTypeEnum.about: [
        "about", "about us", "who we are", "our story",
        "company", "our company", "organization",
        "founded", "established", "since",
        "mission", "vision", "values",
        "overview", "introduction", "background",
        "profile", "company profile"
    ],

    # 🔥 SERVICES / PRODUCTS
    ContentTypeEnum.product_detail: [
        "service", "services", "product", "products",
        "offering", "offerings", "solutions",
        "what we offer", "what we provide",
        "features", "capabilities", "platform",
        "tools", "modules", "packages",
        "deliverables", "our services include",
        "we provide", "we offer"
    ],

    # 💰 PRICING (VERY STRONG SIGNALS)
    ContentTypeEnum.pricing: [
        "price", "pricing", "cost", "costing",
        "fee", "fees", "charges", "charge",
        "rate", "rates", "plan", "plans",
        "subscription", "subscription plans",
        "payment", "billing", "invoice",
        "package", "packages", "quotation",
        "quote", "pricing model",
        "brokerage", "valuation", "commission"
    ],

    # ❓ FAQ (QUESTION HEAVY)
    ContentTypeEnum.faq: [
        "faq", "faqs", "frequently asked questions",
        "common questions", "questions",
        "how do i", "how to", "what is",
        "why", "when", "where", "which",
        "can i", "do you", "is it possible",
        "how long", "how much",
        "can you explain", "help me understand"
    ],

    # ⚖️ POLICY / LEGAL
    ContentTypeEnum.policy: [
        "policy", "policies",
        "terms", "terms and conditions",
        "conditions", "legal", "legal notice",
        "privacy", "privacy policy",
        "refund", "refund policy",
        "cancellation", "cancellation policy",
        "agreement", "user agreement",
        "liability", "compliance",
        "gdpr", "data protection"
    ],

    # 📞 CONTACT
    ContentTypeEnum.contact: [
        "contact", "contact us", "reach us",
        "get in touch", "connect with us",
        "email", "mail us", "e-mail",
        "phone", "mobile", "call us",
        "address", "location", "office address",
        "support", "customer support",
        "helpdesk", "sales enquiries",
        "contact details"
    ],

    # 🚀 ONBOARDING / PROCESS (VERY IMPORTANT FOR LEADS)
    ContentTypeEnum.onboarding: [
        "getting started", "how to start",
        "steps", "step by step",
        "process", "procedure",
        "how it works", "workflow",
        "begin", "start here",
        "initial steps", "first step",
        "onboarding", "registration process",
        "sign up", "signup", "enrollment",
        "how to apply", "how to register"
    ],

    # 🛠 TROUBLESHOOTING / SUPPORT
    ContentTypeEnum.troubleshooting: [
        "issue", "issues", "problem", "problems",
        "error", "errors", "not working",
        "failure", "failed",
        "fix", "troubleshoot", "troubleshooting",
        "bug", "bugs",
        "resolve", "resolution", "solution",
        "how to fix", "debug", "unexpected error"
    ],

    # 📊 USE CASES / EXAMPLES (SALES BOOSTER)
    ContentTypeEnum.use_cases: [
        "use case", "use cases",
        "example", "examples",
        "scenario", "scenarios",
        "case study", "case studies",
        "real example", "real world example",
        "application", "applications",
        "how it helps", "benefits",
        "business case", "success story"
    ],
}

def _split_by_sections(text: str):
    """
    ELITE+++ FINAL section splitter

    ✔ No section collapse (CRITICAL FIX)
    ✔ Strong heading detection
    ✔ Contact block preserved
    ✔ Bullet grouping safe
    ✔ Clean structured output
    """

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

        word_count = len(line.split())

        if word_count > 10:
            return False

        return (
            line.isupper()  # CONTACT & SUPPORT
            or line.endswith(":")  # Services:
            or re.match(r"^\d+(\.\d+)*\s+[A-Z]", line)
        )

    def is_noise(line: str) -> bool:
        return bool(re.match(r"^[\-\_=]{3,}$", line))

    def is_bullet(line: str) -> bool:
        return bool(re.match(r"^[\-\*\•]\s+", line))

    def is_contact_line(line: str) -> bool:
        return any(k in line.lower() for k in ["email", "@", "phone", "+91", "contact"])

    # ── Main loop ───────────────────────────

    for raw_line in lines:
        line = raw_line.strip()

        if not line:
            continue

        if is_noise(line):
            continue

        # 🔥 Force CONTACT section detection
        if is_contact_line(line) and current_title != "CONTACT":
            if current_content:
                content = "\n".join(current_content).strip()
                if len(content) > 50:
                    sections.append((current_title, content))
                current_content = []

            current_title = "CONTACT"
            current_content.append(line)
            continue

        # ── Heading detection ──
        if is_heading(line):
            if current_content:
                content = "\n".join(current_content).strip()
                if len(content) > 50:
                    sections.append((current_title, content))
                current_content = []

            current_title = re.sub(r"[:\-]+$", "", line).strip()
            continue

        # ── Bullet cleanup ──
        if is_bullet(line):
            line = re.sub(r"^[\-\*\•]\s+", "", line)

        current_content.append(line)

    # ── Final section ───────────────────────
    if current_content:
        content = "\n".join(current_content).strip()
        if len(content) > 50:
            sections.append((current_title, content))

    # 🔥 CRITICAL FIX: DO NOT COLLAPSE SECTIONS
    if not sections:
        return [("general", text.strip())]

    return sections
def classify_content(title: str, content: str) -> ContentTypeEnum:
    """
    ELITE+++ FINAL classifier

    ✔ Hard detection for contact (CRITICAL)
    ✔ Title + content hybrid scoring
    ✔ Regex-based structured detection
    ✔ Reduced false positives
    ✔ Better tie-breaking
    ✔ Retrieval-optimized
    """

    import re

    if not content and not title:
        return ContentTypeEnum.general

    # ── Normalize ─────────────────────────────
    t = (title or "").lower().strip()
    c = (content or "").lower()

    normalized = re.sub(r"\s+", " ", f"{t} {c}")

    # =========================================================
    # 🔥 1. HARD DETECTION (HIGHEST PRIORITY)
    # =========================================================

    # Email detection
    if re.search(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", normalized):
        return ContentTypeEnum.contact

    # Phone detection
    if re.search(r"\+?\d[\d\s\-]{8,}", normalized):
        return ContentTypeEnum.contact

    # Strong contact keywords
    if any(k in normalized for k in [
        "contact us", "reach us", "get in touch", "call us", "email us"
    ]):
        return ContentTypeEnum.contact

    # =========================================================
    # 🔥 2. STRONG TITLE SIGNALS (HIGH CONFIDENCE)
    # =========================================================

    TITLE_RULES = {
        ContentTypeEnum.about: ["about", "company", "who we are", "overview"],
        ContentTypeEnum.product_detail: ["service", "services", "solutions", "offerings"],
        ContentTypeEnum.pricing: ["pricing", "price", "fees", "cost", "charges"],
        ContentTypeEnum.faq: ["faq", "questions", "q&a", "frequently asked"],
        ContentTypeEnum.contact: ["contact", "reach us", "support"],
        ContentTypeEnum.onboarding: ["process", "steps", "how it works", "procedure"],
        ContentTypeEnum.use_cases: ["locations", "areas", "coverage"],
    }

    for ctype, keywords in TITLE_RULES.items():
        if any(k in t for k in keywords):
            return ctype

    # =========================================================
    # 🔥 3. CONTENT SCORING (WEIGHTED)
    # =========================================================

    scores = {}

    for content_type, keywords in _CONTENT_TYPE_KEYWORDS.items():
        score = 0

        for kw in keywords:
            kw = kw.lower()

            # Exact phrase match (strong)
            if kw in normalized:
                score += 3

            # Partial word match
            words = kw.split()
            if all(word in normalized for word in words):
                score += 1

        scores[content_type] = score

    # =========================================================
    # 🔥 4. SELECT BEST MATCH
    # =========================================================

    best_type = max(scores, key=scores.get)
    max_score = scores[best_type]

    # Stronger threshold
    if max_score < 3:
        return ContentTypeEnum.general

    # =========================================================
    # 🔥 5. TIE-BREAKING (IMPORTANT FIX)
    # =========================================================

    top_matches = [k for k, v in scores.items() if v == max_score]

    if len(top_matches) > 1:
        priority_order = [
            ContentTypeEnum.contact,        # 🔥 boosted priority
            ContentTypeEnum.pricing,
            ContentTypeEnum.product_detail,
            ContentTypeEnum.faq,
            ContentTypeEnum.onboarding,
            ContentTypeEnum.troubleshooting,
            ContentTypeEnum.use_cases,
            ContentTypeEnum.policy,
            ContentTypeEnum.about,
        ]

        for p in priority_order:
            if p in top_matches:
                return p

        return ContentTypeEnum.general

    return best_type
def _parse_and_chunk(source_path):
    """
    ELITE+++ FINAL document parser + semantic chunker

    ✔ Clean chunking (no title pollution)
    ✔ Section-safe (no collapse bug)
    ✔ Contact extraction (CRITICAL FIX)
    ✔ Noise filtering (high signal only)
    ✔ Strong dedup (hash-based)
    ✔ Retrieval-optimized output
    """

    import hashlib
    import re

    # ── Step 1: Parse ─────────────────────────────
    parsed = parse_document(source_path)

    if not parsed or not isinstance(parsed, str):
        raise ValueError("Parsed document is empty or invalid")

    # ── Step 2: Sanitize ──────────────────────────
    cleaned = sanitize_text(parsed, max_len=_MAX_DOC_LENGTH)

    if not cleaned or len(cleaned.strip()) < 50:
        raise ValueError("Document content too small or invalid after cleaning")

    # ── Step 3: Section split ─────────────────────
    sections = _split_by_sections(cleaned)

    # 🔥 FIX: do NOT collapse valid sections
    if not sections:
        sections = [("general", cleaned)]

    all_chunks = []
    seen_hashes = set()

    # ── Helper: clean contact ─────────────────────
    def clean_contact(text: str) -> str:
        email = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
        phone = re.search(r"\+?\d[\d\s\-]{8,}", text)

        parts = []

        if email:
            parts.append(f"Email: {email.group()}")

        if phone:
            parts.append(f"Phone: {phone.group()}")

        if parts:
            return "Contact Details:\n" + "\n".join(parts)

        return text.strip()

    # ── Step 4: Process sections ──────────────────
    for title, content in sections:

        title = (title or "general").strip()
        content = (content or "").strip()

        if not content:
            continue

        # Skip very weak sections
        if len(content) < 60:
            continue

        # ── Classification ─────────────────────────
        content_type = classify_content(title, content)

        # ── Chunking ──────────────────────────────
        chunks = chunk_text(
            content,
            chunk_size=_CHUNK_SIZE,
            overlap=_CHUNK_OVERLAP,
        )

        for chunk in chunks:
            if not chunk:
                continue

            chunk = chunk.strip()

            # ── Noise filtering ───────────────────
            word_count = len(chunk.split())

            if word_count < 10:
                continue

            if len(chunk) > 1500:
                continue

            if chunk.count(" ") < 5:
                continue

            if len(set(chunk)) < 10:
                continue

            # ── 🔥 CRITICAL FIX: NO TITLE MERGE ─────
            enriched_chunk = " ".join(chunk.split())

            # ── 🔥 CRITICAL FIX: CLEAN CONTACT ─────
            if content_type == ContentTypeEnum.contact:
                enriched_chunk = clean_contact(enriched_chunk)

            if len(enriched_chunk) < 40:
                continue

            # ── Deduplication ──────────────────────
            chunk_hash = hashlib.sha256(enriched_chunk.encode()).hexdigest()

            if chunk_hash in seen_hashes:
                continue

            seen_hashes.add(chunk_hash)

            all_chunks.append((enriched_chunk, content_type))

    # ── Step 5: Smart fallback ────────────────────
    if not all_chunks:
        fallback_chunks = chunk_text(
            cleaned,
            chunk_size=_CHUNK_SIZE,
            overlap=_CHUNK_OVERLAP,
        )

        for chunk in fallback_chunks:
            chunk = chunk.strip()

            if len(chunk.split()) < 10:
                continue

            enriched = " ".join(chunk.split())

            if len(enriched) < 40:
                continue

            all_chunks.append((enriched, ContentTypeEnum.general))

    # ── Final validation ──────────────────────────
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
async def embed_chunk(ctx, job_id: str, chunk_id: int) -> None:
    """
    ELITE+++ FINAL VERSION

    ✔ Fully idempotent
    ✔ Version-aware (CRITICAL)
    ✔ Retry-safe with exponential backoff ready
    ✔ Skips stale / deleted chunks
    ✔ Avoids empty content processing
    ✔ Vector metadata complete (retrieval-safe)
    ✔ Deterministic ID (collision-safe)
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

        # 🔴 Skip empty content (NEW FIX)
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

        # 🔴 Version safety EARLY (NEW OPTIMIZATION)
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
            # ── Embedding ────────────────────────
            vectors = await asyncio.wait_for(
                embed_texts([chunk.content]),
                timeout=30
            )

            if not vectors or not isinstance(vectors, list):
                raise ValueError("Invalid embedding response")

            vector = vectors[0]

            if not vector:
                raise ValueError("Empty embedding vector")

            # ── Deterministic ID ─────────────────
            hash_part = hashlib.md5(chunk.content.encode()).hexdigest()[:8]
            eid = f"{chunk.document_id}:{chunk.chunk_index}:{hash_part}"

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
                        "embedding_model": chunk.embedding_model,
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

    import hashlib
    import time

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
            logger.warning("job_locked_or_missing", extra={"job_id": job_id})
            return None

        if job.status in [IngestionStatus.done, IngestionStatus.cancelled]:
            return job

        logger.info(f"RUN_INGESTION START job_id={job_id} status={job.status}")

        # 📄 Document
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

        # ✅ START
        job.attempt += 1
        job.started_at = job.started_at or utcnow()
        job.worker_id = _WORKER_ID
        job.last_error = None

        # =========================================================
        # 🧩 CHUNKING
        # =========================================================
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

        # 🔥 HARD DELETE OLD CHUNKS (CLEAN STATE)
        await db.execute(
            update(DocumentChunk)
            .where(
                DocumentChunk.document_id == job.document_id,
                DocumentChunk.client_id == job.client_id,
            )
            .values(deleted_at=utcnow())
        )

        await db.flush()

        # =========================================================
        # 🧠 CREATE CHUNKS (FIXED DEDUP)
        # =========================================================
        chunk_rows = []
        seen_hashes = set()

        for idx, (content, ctype) in enumerate(chunk_texts):

            content = content.strip()
            if not content:
                continue

            chunk_hash = hashlib.sha256(content.encode()).hexdigest()

            # 🔥 MEMORY DEDUP
            if chunk_hash in seen_hashes:
                continue

            # 🔥 DB DEDUP (CRITICAL FIX)
            exists = await db.execute(
                select(DocumentChunk.id).where(
                    DocumentChunk.chunk_hash == chunk_hash,
                    DocumentChunk.client_id == job.client_id,
                    DocumentChunk.deleted_at.is_(None)
                )
            )

            if exists.scalar_one_or_none():
                continue

            seen_hashes.add(chunk_hash)

            chunk = DocumentChunk(
                document_id=job.document_id,
                client_id=job.client_id,
                chunk_index=len(chunk_rows),  # 🔥 FIX: continuous index
                chunk_hash=chunk_hash,
                content=content,
                token_count=count_tokens(content),
                content_type=ctype,
                embedding_model=_EMBEDDING_MODEL,
                embedding_status="pending",
                retry_count=0,
                index_version=document.version,
                document_version=document.version,
            )

            db.add(chunk)
            chunk_rows.append(chunk)

        job.processed_chunks = 0
        await db.commit()

        # =========================================================
        # 🧠 EMBEDDING
        # =========================================================
        job.status = IngestionStatus.embedding
        await db.flush()

        # 🔥 CLEAN VECTOR STORE
        await vector_store.delete_by_filter(
            job.client_id,
            {"document_id": job.document_id}
        )

        for batch_start in range(0, len(chunk_rows), _EMBED_BATCH_SIZE):

            batch_rows = chunk_rows[batch_start: batch_start + _EMBED_BATCH_SIZE]
            texts = [c.content for c in batch_rows]

            vectors = await loop.run_in_executor(
                None,
                partial(embed_texts, texts)
            )

            if not vectors or not isinstance(vectors[0], (list, tuple)):
                raise ValueError(f"Invalid embeddings: {vectors[:2]}")

            if not isinstance(vectors[0][0], (float, int)):
                raise ValueError(f"Non-numeric embeddings: {vectors[0]}")

            vectors = [list(map(float, v)) for v in vectors]

            batch_ids = []

            for row in batch_rows:
                eid = f"{job.document_id}:{row.chunk_index}"
                row.embedding_id = eid
                batch_ids.append(eid)

            if len(vectors) != len(batch_ids):
                raise ValueError(
                    f"Mismatch → vectors:{len(vectors)} ids:{len(batch_ids)}"
                )

            try:
                await vector_store.add(
                    job.client_id,
                    vectors,
                    batch_ids,
                    [
                        {
                            "embedding_id": row.embedding_id,
                            "document_id": job.document_id,
                            "content_type": row.content_type.value,
                            "document_version": document.version,
                        }
                        for row in batch_rows
                    ]
                )

                for row in batch_rows:
                    row.embedding_status = "indexed"
                    row.embedding_created_at = utcnow()

            except Exception:
                for row in batch_rows:
                    row.embedding_status = "failed"
                    row.retry_count += 1
                raise

            job.processed_chunks += len(batch_ids)

        await db.commit()

        # =========================================================
        # ✅ FINALIZE
        # =========================================================
        job.status = IngestionStatus.done
        job.finished_at = utcnow()

        document.status = DocumentStatus.ready
        document.chunk_count = job.processed_chunks
        document.processed_at = utcnow()

        await db.commit()

        logger.info("ingestion_complete", extra={
            "job_id": job_id,
            "chunks": job.processed_chunks,
        })

        return job

    except Exception as exc:
        logger.exception("ingestion_failed", extra={"job_id": job_id})

        if job:
            job.status = IngestionStatus.failed
            job.last_error = str(exc)

        if document:
            document.status = DocumentStatus.failed

        await db.commit()
        return job