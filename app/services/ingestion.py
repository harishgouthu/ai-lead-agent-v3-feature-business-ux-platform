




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

from sqlalchemy import delete, select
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

from sqlalchemy.exc import IntegrityError


# ── Add this constant at module level (fix #9) ────────────────────────────────
_EMBEDDING_MODEL = "all-MiniLM-L6-v2"

# ── Move this to module-level imports (fix #10) ───────────────────────────────
from sqlalchemy import delete, select, update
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
import tiktoken

_tokenizer = tiktoken.get_encoding("cl100k_base")

def count_tokens(text: str) -> int:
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
    Advanced section splitter (10/10 version)

    Handles:
    - messy PDFs
    - bullet grouping
    - numbered headings
    - weak structure fallback
    """

    import re

    if not text or not isinstance(text, str):
        return []

    sections = []
    current_title = "general"
    current_content = []

    lines = text.split("\n")

    def is_heading(line: str) -> bool:
        if not line:
            return False

        word_count = len(line.split())

        # Too long → not heading
        if word_count > 10:
            return False

        # Avoid weak lines
        if word_count <= 2 and not line.isupper():
            return False

        # Strong signals
        return (
            line.isupper()
            or line.endswith(":")
            or re.match(r"^\d+(\.\d+)*\s+[A-Z]", line)  # numbered headings
            or re.match(r"^[A-Z][A-Za-z0-9\s\-]{3,60}$", line)
        )

    def is_noise(line: str) -> bool:
        return bool(re.match(r"^[\-\_=]{3,}$", line))

    def is_bullet(line: str) -> bool:
        return bool(re.match(r"^[\-\*\•]\s+", line))

    for raw_line in lines:
        line = raw_line.strip()

        if not line:
            continue

        if is_noise(line):
            continue

        # ── Heading detection ──
        if is_heading(line):
            if current_content:
                content = "\n".join(current_content).strip()

                if len(content) > 40:
                    sections.append((current_title, content))

                current_content = []

            current_title = re.sub(r"[:\-]+$", "", line).strip()
            continue

        # ── Bullet handling (group properly) ──
        if is_bullet(line):
            line = re.sub(r"^[\-\*\•]\s+", "", line)

        current_content.append(line)

    # Last section
    if current_content:
        content = "\n".join(current_content).strip()
        if len(content) > 40:
            sections.append((current_title, content))

    # 🔥 Fallback for bad PDFs
    if not sections or len(sections) < 2:
        return [("general", text.strip())]

    return sections

def classify_content(title: str, content: str) -> ContentTypeEnum:
    """
    Final unified classifier (10/10 production version)

    Combines:
    - Title-based strong signals
    - Content-based weighted scoring
    - Thresholding + tie-breaking
    """

    import re

    if not content and not title:
        return ContentTypeEnum.general

    # ── Normalize ─────────────────────────────
    t = (title or "").lower().strip()
    c = (content or "").lower()

    normalized = re.sub(r"\s+", " ", f"{t} {c}")

    # ── Strong TITLE signals (high priority) ───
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
            return ctype  # 🔥 immediate return (strong signal)

    # ── Content scoring (fallback) ─────────────
    scores = {}

    for content_type, keywords in _CONTENT_TYPE_KEYWORDS.items():
        score = 0

        for kw in keywords:
            kw = kw.lower()

            # Strong phrase match
            if kw in normalized:
                score += 2

            # Word-level match
            words = kw.split()
            if all(word in normalized for word in words):
                score += 1

        scores[content_type] = score

    # ── Select best match ──────────────────────
    best_type = max(scores, key=scores.get)
    max_score = scores[best_type]

    # ── Thresholding ───────────────────────────
    if max_score < 2:
        return ContentTypeEnum.general

    # ── Tie-breaking ───────────────────────────
    top_matches = [k for k, v in scores.items() if v == max_score]

    if len(top_matches) > 1:
        priority_order = [
            ContentTypeEnum.pricing,
            ContentTypeEnum.product_detail,
            ContentTypeEnum.faq,
            ContentTypeEnum.onboarding,
            ContentTypeEnum.troubleshooting,
            ContentTypeEnum.use_cases,
            ContentTypeEnum.contact,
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
    Final 10/10 document parser + semantic chunker for RAG systems.

    Features:
    - Robust parsing + sanitization
    - Smart section splitting with fallback
    - Unified classification (title + content)
    - Strong noise filtering
    - Context-aware chunking
    - Hash-based deduplication
    """

    import hashlib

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

    if not sections or len(sections) < 2:
        sections = [("general", cleaned)]

    all_chunks = []
    seen_hashes = set()

    # ── Step 4: Process sections ──────────────────
    for title, content in sections:

        title = (title or "general").strip()
        content = (content or "").strip()

        # Skip weak sections
        if len(content) < 80:
            continue

        # 🔥 Unified classification (FINAL FIX)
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

            if word_count < 12:
                continue

            if len(chunk) > 2000:
                continue

            # Avoid low-signal junk
            if chunk.count(" ") < 5:
                continue

            # ── Context enrichment ────────────────
            enriched_chunk = f"{title}\n{chunk}"

            # Normalize whitespace
            enriched_chunk = " ".join(enriched_chunk.split())

            if len(enriched_chunk) < 40:
                continue

            # ── Deduplication ────────────────────
            chunk_hash = hashlib.sha256(enriched_chunk.encode()).hexdigest()

            if chunk_hash in seen_hashes:
                continue

            seen_hashes.add(chunk_hash)

            all_chunks.append((enriched_chunk, content_type))

    # ── Step 5: Final fallback ────────────────────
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

            all_chunks.append((enriched, ContentTypeEnum.general))

    if not all_chunks:
        raise ValueError("No valid chunks generated from document")

    return all_chunks
# ── Job management helpers ─────────────────────────────────────────────────────


async def create_ingestion_job(
    document_id: int,
    client_id: str,
    db: AsyncSession,
) -> IngestionJob:

    # ── Validate inputs ─────────────────────────────
    if not document_id:
        raise ValueError("document_id is required")

    if not client_id:
        raise ValueError("client_id is required")

    # ── Prevent duplicate active jobs ───────────────
    existing_job = (
        await db.execute(
            select(IngestionJob).where(
                IngestionJob.document_id == document_id,
                IngestionJob.client_id == client_id,
                IngestionJob.status.in_([
                    IngestionStatus.queued,
                    IngestionStatus.chunking,
                    IngestionStatus.embedding,
                    IngestionStatus.indexing,
                ])
            )
        )
    ).scalar_one_or_none()

    if existing_job:
        logger.info(
            "Returning existing active job: job_id=%s document_id=%s",
            existing_job.id, document_id
        )
        return existing_job

    # ── Create DB job ───────────────────────────────
    job = IngestionJob(
        document_id=document_id,
        client_id=client_id,
        status=IngestionStatus.queued,
    )

    db.add(job)
    await db.flush()

    # ── Enqueue with retry ──────────────────────────
    MAX_RETRIES = 3
    redis = await get_redis_pool()  # ✅ get once

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            await asyncio.wait_for(
                redis.enqueue_job(
                    "process_document",
                    str(job.id),
                    client_id,
                ),
                timeout=5
            )

            logger.info(
                "Job enqueued successfully: job_id=%s attempt=%d",
                job.id, attempt
            )
            break

        except Exception as e:
            logger.warning(
                "Enqueue attempt %d failed for job_id=%s: %s",
                attempt, job.id, str(e),
                exc_info=True
            )

            if attempt == MAX_RETRIES:
                # 🚨 Prevent ghost job
                job.status = IngestionStatus.failed
                job.last_error = f"enqueue_failed_after_retries: {str(e)}"
                await db.flush()

                logger.error(
                    "Enqueue permanently failed: job_id=%s",
                    job.id
                )

                raise RuntimeError("Failed to enqueue ingestion job") from e

            await asyncio.sleep(min(2 * attempt, 5))

    # ── Success log ─────────────────────────────────
    logger.info(
        "Ingestion job created and enqueued: job_id=%s document_id=%d client_id=%s",
        job.id, document_id, client_id,
    )

    return job


async def get_latest_job(
    document_id: int,
    db: AsyncSession,
) -> IngestionJob | None:
    """
    Return the most recent valid ingestion job for a document.

    Rules:
    - Excludes failed jobs
    - Prefers completed jobs over in-progress
    - Deterministic ordering
    """

    # ── Validate input ─────────────────────────────
    if not document_id:
        raise ValueError("document_id is required")

    try:
        result = await asyncio.wait_for(
            db.execute(
                select(IngestionJob)
                .where(
                    IngestionJob.document_id == document_id,
                    IngestionJob.status != IngestionStatus.failed
                )
                .order_by(
                    IngestionJob.finished_at.desc().nullslast(),  # prefer completed
                    IngestionJob.queued_at.desc(),
                    IngestionJob.id.desc(),
                )
                .limit(1)
            ),
            timeout=5
        )

        return result.scalar_one_or_none()

    except asyncio.TimeoutError:
        logger.error(
            "DB timeout in get_latest_job: document_id=%s",
            document_id
        )
        return None

    except Exception:
        logger.exception(
            "Error fetching latest ingestion job: document_id=%s",
            document_id
        )
        return None


# ── Main pipeline ──────────────────────────────────────────────────────────────


from sqlalchemy.exc import IntegrityError

async def run_ingestion_job(job_id: str, db: AsyncSession) -> IngestionJob:
    start_time = time.time()
    SEMAPHORE = asyncio.Semaphore(3)

    async def _run():
        try:
            job_uuid = uuid.UUID(job_id)
        except ValueError:
            raise ValueError(f"Invalid job_id format: {job_id}")

        # ───── Lock job row (concurrency-safe) ─────
        job = (
            await db.execute(
                select(IngestionJob)
                .where(IngestionJob.id == job_uuid)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()

        if not job:
            logger.warning("job_locked_or_missing", extra={"job_id": job_id})
            return None

        document = (
            await db.execute(
                select(Document).where(
                    Document.id == job.document_id,
                    Document.client_id == job.client_id,
                )
            )
        ).scalar_one_or_none()

        if not document:
            raise ValueError(f"Document not found: {job_id}")

        job.attempt += 1
        job.started_at = job.started_at or utcnow()
        job.worker_id = _WORKER_ID
        job.last_error = None

        # ───── TRANSACTION START (FIXED) ─────
        async with db.begin():

            # ───── Chunking ─────
            job.status = IngestionStatus.chunking
            document.status = DocumentStatus.processing

            loop = asyncio.get_running_loop()
            source_path = document_store.safe_path(job.client_id, document.filename)

            chunk_texts = await asyncio.wait_for(
                loop.run_in_executor(None, partial(_parse_and_chunk, source_path)),
                timeout=60
            )

            if not chunk_texts:
                raise ValueError("No content extracted")

            job.total_chunks = len(chunk_texts)
            job.processed_chunks = 0

            # ───── STRICT VECTOR DELETE (HARD GUARANTEE) ─────
            old_ids = (
                await db.execute(
                    select(DocumentChunk.embedding_id).where(
                        DocumentChunk.document_id == job.document_id,
                        DocumentChunk.client_id == job.client_id,
                        DocumentChunk.deleted_at.is_(None),
                    )
                )
            ).scalars().all()

            old_ids = [i for i in old_ids if i]

            if old_ids:
                success = False
                for attempt in range(3):
                    try:
                        await vector_store.delete_by_ids(job.client_id, old_ids)
                        success = True
                        break
                    except Exception:
                        await asyncio.sleep(2 ** attempt)

                if not success:
                    raise RuntimeError("Vector deletion failed — aborting ingestion")

            # ───── Soft delete old chunks ─────
            await db.execute(
                update(DocumentChunk)
                .where(
                    DocumentChunk.document_id == job.document_id,
                    DocumentChunk.client_id == job.client_id,
                    DocumentChunk.deleted_at.is_(None),
                )
                .values(deleted_at=utcnow())
            )

            # ───── Insert chunks (idempotent) ─────
            chunk_rows = []
            seen_hashes = set()

            for idx, (content, ctype) in enumerate(chunk_texts):
                chunk_hash = hashlib.sha256(content.encode()).hexdigest()

                if chunk_hash in seen_hashes:
                    continue
                seen_hashes.add(chunk_hash)

                chunk = DocumentChunk(
                    document_id=job.document_id,
                    client_id=job.client_id,
                    chunk_index=idx,
                    chunk_hash=chunk_hash,
                    content=content,
                    token_count=count_tokens(content),
                    content_type=ctype,
                    embedding_model=_EMBEDDING_MODEL,
                )

                try:
                    db.add(chunk)
                    chunk_rows.append(chunk)
                except IntegrityError:
                    continue

            await db.flush()

            # ───── Embedding + Indexing ─────
            job.status = IngestionStatus.embedding

            for batch_start in range(0, len(chunk_rows), _EMBED_BATCH_SIZE):

                batch_rows = chunk_rows[batch_start: batch_start + _EMBED_BATCH_SIZE]
                texts = [c.content for c in batch_rows]

                async with SEMAPHORE:
                    vectors = await asyncio.wait_for(
                        loop.run_in_executor(None, partial(embed_texts, texts)),
                        timeout=60
                    )

                if len(vectors) != len(texts):
                    raise ValueError("Embedding mismatch")

                batch_ids = []
                metadata = []

                for i, row in enumerate(batch_rows):
                    # ✅ Deterministic embedding_id (FIXED)
                    hash_part = hashlib.md5(row.content.encode()).hexdigest()[:8]
                    eid = f"{job.document_id}:{row.chunk_index}:{hash_part}"

                    row.embedding_id = eid
                    batch_ids.append(eid)

                    # ✅ Metadata (CRITICAL FIX)
                    metadata.append({
                        "embedding_id": eid,
                        "document_id": row.document_id,
                        "content_type": row.content_type.value,
                    })

                await db.flush()

                # ───── Vector insert with rollback safety ─────
                try:
                    await asyncio.wait_for(
                        vector_store.add(job.client_id, vectors, batch_ids, metadata),
                        timeout=30
                    )
                except Exception as e:
                    logger.error("vector_insert_failed", extra={"error": str(e)})

                    for row in batch_rows:
                        row.embedding_id = None

                    await db.flush()
                    raise RuntimeError("Vector indexing failed — rolled back DB state")

                job.processed_chunks += len(batch_ids)

            # ───── Finalize ─────
            job.status = IngestionStatus.done
            job.finished_at = utcnow()

            document.status = DocumentStatus.ready
            document.chunk_count = len(chunk_rows)
            document.processed_at = utcnow()
            document.error_message = None

        # ───── Logging + Metrics ─────
        duration = time.time() - start_time

        logger.info(
            "job_completed",
            extra={
                "job_id": job_id,
                "client_id": job.client_id,
                "chunks": len(chunk_rows),
                "duration": duration,
            }
        )

        return job

    # ───── GLOBAL TIMEOUT (CRITICAL FIX) ─────
    try:
        return await asyncio.wait_for(_run(), timeout=600)

    except Exception as exc:
        logger.exception("job_failed", extra={"job_id": job_id})

        job.last_error = str(exc)
        job.error_type = type(exc).__name__
        job.finished_at = utcnow()

        redis = await get_redis_pool()

        try:
            if job.attempt < job.max_attempts:
                job.status = IngestionStatus.queued

                import random
                delay = min(60, (2 ** job.attempt) + random.uniform(0, 1))
                await asyncio.sleep(delay)

                await redis.enqueue_job("process_document", job_id, job.client_id)

            else:
                job.status = IngestionStatus.failed
                document.status = DocumentStatus.failed
                document.error_message = str(exc)

                failed = FailedJob(
                    job_id=str(job.id),
                    client_id=job.client_id,
                    error=str(exc),
                )
                db.add(failed)

        finally:
            await redis.aclose()

        await db.commit()
        return job