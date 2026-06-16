




from __future__ import annotations

from app.services.chat_flow.dynamic_source_definition_service import DynamicSourceDefinitionService
from app.services.structured_option_extractor import StructuredOptionExtractor
from app.services.structured_option_service import StructuredOptionService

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
    retrieval in retriever.py(new). Without this, all chunks fall back to 'general'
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
import tempfile
import requests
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
from pathlib import Path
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

    ContentTypeEnum.documents: [
        "pan card",
        "aadhaar",
        "documents",
        "kyc",
        "bank statements",
        "itr",
        "passport",
        "title deed",
        "encumbrance",
        "tax receipts",
        "noc",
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

    def normalize(line: str) -> str:
        return " ".join(line.strip().split())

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

    # 🔥 CONTACT DETECTION
    def has_strong_contact(line: str) -> bool:
        return bool(
            re.search(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", line)
            or re.search(r"\+?\d[\d\s\-]{8,}", line)
        )

    def has_weak_contact(line: str) -> bool:
        line_lower = line.lower()
        return any(k in line_lower for k in [
            "contact:",
            "contact details",
            "email:",
            "phone:",
            "mobile:",
            "sales enquiries",
            "working hours",
            "response time",
        ])

    # ── State ───────────────────────────────
    in_contact_block = False

    # ── Main Loop ───────────────────────────

    for raw_line in lines:
        line = normalize(raw_line)

        if not line or is_noise(line):
            continue

        strong = has_strong_contact(line)
        weak = has_weak_contact(line)

        # ─────────────────────────────────
        # 🔥 FAQ SPLIT (CRITICAL FIX)
        # ─────────────────────────────────
        if line.lower().startswith("q:"):
            if current_content:
                sections.append((current_title, "\n".join(current_content).strip()))
            current_title = "FAQ"
            current_content = [line]
            continue

        # ─────────────────────────────────
        # 🔴 CONTACT BLOCK START
        # ─────────────────────────────────
        if strong:
            if current_title != "CONTACT":
                if current_content:
                    sections.append((current_title, "\n".join(current_content).strip()))
                current_title = "CONTACT"
                current_content = []

            in_contact_block = True
            current_content.append(line)
            continue

        # ─────────────────────────────────
        # 🟡 WEAK CONTACT (ONLY INSIDE BLOCK)
        # ─────────────────────────────────
        if weak and in_contact_block:
            current_content.append(line)
            continue

        # ─────────────────────────────────
        # 🔴 CONTACT BLOCK END
        # ─────────────────────────────────
        if in_contact_block and not strong and not weak:
            if current_content:
                sections.append((current_title, "\n".join(current_content).strip()))
            current_title = "general"
            current_content = []
            in_contact_block = False

        # ─────────────────────────────────
        # 🏷 HEADING DETECTION
        # ─────────────────────────────────
        if is_heading(line):
            if current_content:
                sections.append((current_title, "\n".join(current_content).strip()))
                current_content = []

            current_title = re.sub(r"[:\-]+$", "", line).strip()
            continue

        # ─────────────────────────────────
        # 🔹 BULLET CLEANUP
        # ─────────────────────────────────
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
    text = re.sub(r"\s+", " ", f"{t} {c}")

    # ─────────────────────────────────────────────
    # 🔴 1. CONTACT (HIGHEST PRIORITY — HARD RULE)
    # ─────────────────────────────────────────────
    if re.search(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", text):
        return ContentTypeEnum.contact

    if re.search(r"\+?\d[\d\s\-]{8,}", text):
        return ContentTypeEnum.contact

    if "contact" in t or "reach us" in t:
        return ContentTypeEnum.contact

    # ─────────────────────────────────────────────
    # 📄 2. DOCUMENTS (HIGH PRIORITY)
    # ─────────────────────────────────────────────
    if any(k in text for k in [
        "pan card", "aadhaar", "documents", "kyc",
        "bank statements", "itr", "passport",
        "title deed", "encumbrance", "tax receipts", "noc"
    ]):
        return ContentTypeEnum.documents

    # ─────────────────────────────────────────────
    # 🟡 3. ONBOARDING (STRUCTURE FIRST)
    # ─────────────────────────────────────────────
    if re.search(r"\b(step\s*\d+|\d+\.)", text):
        return ContentTypeEnum.onboarding

    if any(k in text for k in [
        "process", "procedure", "how it works",
        "apply", "schedule", "registration",
        "getting started"
    ]):
        return ContentTypeEnum.onboarding

    # ─────────────────────────────────────────────
    # ❌ 4. NEGATIVE FILTER FOR PRICING (CRITICAL FIX)
    # ─────────────────────────────────────────────
    if any(k in text for k in [
        "price negotiation",
        "negotiate",
        "help you get best price"
    ]):
        return ContentTypeEnum.product_detail

    # ─────────────────────────────────────────────
    # 🔴 5. PRICING (STRICT — FIXED)
    # ─────────────────────────────────────────────
    pricing_signals = [
        "₹", "%", "percent", "fee", "fees",
        "cost", "charges", "brokerage", "commission",
        "rent", "per month", "per year"
    ]

    pricing_score = sum(1 for k in pricing_signals if k in text)

    has_number = bool(re.search(r"\d", text))

    # Strong pricing detection
    if pricing_score >= 2 and has_number:
        return ContentTypeEnum.pricing

    # Strong percentage case
    if "%" in text and any(k in text for k in ["brokerage", "rent", "fee"]):
        return ContentTypeEnum.pricing

    # Title override (strong only)
    if any(k in t for k in ["pricing", "fees", "charges", "cost"]):
        return ContentTypeEnum.pricing

    # ─────────────────────────────────────────────
    # ❓ 6. FAQ (CONTROLLED — FIXED)
    # ─────────────────────────────────────────────
    if text.strip().startswith("q:"):
        return ContentTypeEnum.faq

    if t.startswith(("q:", "faq", "question")):
        return ContentTypeEnum.faq

    # ─────────────────────────────────────────────
    # ⚖️ 7. POLICY
    # ─────────────────────────────────────────────
    if any(k in text for k in [
        "terms", "conditions", "privacy",
        "refund", "cancellation", "policy"
    ]):
        return ContentTypeEnum.policy

    # ─────────────────────────────────────────────
    # 🏢 8. ABOUT
    # ─────────────────────────────────────────────
    if any(k in text for k in [
        "about us", "who we are", "our mission",
        "our vision", "company overview"
    ]):
        return ContentTypeEnum.about

    if "about" in t or "company" in t:
        return ContentTypeEnum.about

    # ─────────────────────────────────────────────
    # 🏗 9. PRODUCT / SERVICES
    # ─────────────────────────────────────────────
    if any(k in text for k in [
        "services", "solutions", "offerings",
        "we provide", "we offer"
    ]):
        return ContentTypeEnum.product_detail

    # ─────────────────────────────────────────────
    # 📊 10. USE CASES
    # ─────────────────────────────────────────────
    if any(k in text for k in [
        "use case", "example", "scenario", "case study"
    ]):
        return ContentTypeEnum.use_cases

    # ─────────────────────────────────────────────
    # 🛠 11. TROUBLESHOOTING
    # ─────────────────────────────────────────────
    if any(k in text for k in [
        "error", "issue", "problem", "not working", "failed"
    ]):
        return ContentTypeEnum.troubleshooting

    # ─────────────────────────────────────────────
    # ⚫ 12. FALLBACK
    # ─────────────────────────────────────────────
    return ContentTypeEnum.general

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

    all_chunks: list[
        tuple[str, ContentTypeEnum]
    ] = []
    seen_hashes: set[str] = set()

    found_pricing = False
    found_contact = False
    found_documents = False

    for title, content in sections:
        title = (title or "general").strip()
        content = (content or "").strip()

        if not content:
            continue

        # ─────────────────────────────────────────────
        # 🔥 CLASSIFICATION
        # ─────────────────────────────────────────────
        content_type = classify_content(title, content)

        # ─────────────────────────────────────────────
        # 🔥 HARD TITLE OVERRIDE (STRONG)
        # ─────────────────────────────────────────────
        t_lower = title.lower()

        if "contact" in t_lower:
            content_type = ContentTypeEnum.contact

        elif any(k in t_lower for k in ["pricing", "fees", "charges", "cost"]):
            content_type = ContentTypeEnum.pricing

        elif any(k in t_lower for k in ["faq", "questions"]):
            content_type = ContentTypeEnum.faq

        elif any(k in t_lower for k in ["document", "kyc"]):
            content_type = ContentTypeEnum.documents

        elif any(k in t_lower for k in ["step", "process"]):
            content_type = ContentTypeEnum.onboarding

        # ─────────────────────────────────────────────
        # 🔥 TRACK CRITICAL TYPES
        # ─────────────────────────────────────────────
        if content_type == ContentTypeEnum.pricing:
            found_pricing = True
        elif content_type == ContentTypeEnum.contact:
            found_contact = True
        elif content_type == ContentTypeEnum.documents:
            found_documents = True

        # ─────────────────────────────────────────────
        # 🔥 DO NOT SPLIT CRITICAL CONTENT
        # ─────────────────────────────────────────────
        if content_type in {
            ContentTypeEnum.contact,
            ContentTypeEnum.pricing,
            ContentTypeEnum.documents
        }:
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

            # ─────────────────────────────────────────────
            # 🔥 FILTER ONLY NON-CRITICAL
            # ─────────────────────────────────────────────
            if content_type not in {
                ContentTypeEnum.contact,
                ContentTypeEnum.pricing,
                ContentTypeEnum.documents
            }:
                if len(chunk.split()) < 10:
                    continue
                if len(chunk) < 40:
                    continue
                if len(chunk) > 1500:
                    continue

            # ─────────────────────────────────────────────
            # 🔥 STRONG DEDUP (TYPE + CONTENT)
            # ─────────────────────────────────────────────
            normalized = " ".join(chunk.split())
            chunk_hash = hashlib.sha256(
                f"{content_type.value}::{normalized}".encode()
            ).hexdigest()

            if chunk_hash in seen_hashes:
                continue

            seen_hashes.add(chunk_hash)
            all_chunks.append((chunk, content_type))

    # ─────────────────────────────────────
    # 🔥 CRITICAL CONTENT GUARANTEE (SAFE)
    # ─────────────────────────────────────

    def safe_add(
            chunk: str,
            ctype: ContentTypeEnum,
    ) -> None:
        """
        Safely add a recovered chunk while preserving
        deduplication guarantees.
        """

        normalized = " ".join(
            chunk.split()
        )

        chunk_hash = hashlib.sha256(
            f"{ctype.value}::{normalized}".encode()
        ).hexdigest()

        if chunk_hash in seen_hashes:
            return

        seen_hashes.add(chunk_hash)

        all_chunks.append(
            (
                chunk,
                ctype,
            )
        )

    # ✅ Pricing recovery (STRICT)
    if not found_pricing:
        for chunk, _ in all_chunks:
            text = chunk.lower()
            if (
                any(k in text for k in ["₹", "%", "brokerage", "fee", "rent"])
                and any(char.isdigit() for char in text)
            ):
                safe_add(chunk, ContentTypeEnum.pricing)
                break

    # ✅ Contact recovery
    if not found_contact:
        for chunk, _ in all_chunks:
            text = chunk.lower()
            if any(k in text for k in ["email", "phone", "contact", "+"]):
                safe_add(chunk, ContentTypeEnum.contact)
                break

    # ✅ Documents recovery
    if not found_documents:
        for chunk, _ in all_chunks:
            text = chunk.lower()
            if any(k in text for k in [
                "pan", "aadhaar", "kyc", "documents",
                "itr", "bank statement", "passport"
            ]):
                safe_add(chunk, ContentTypeEnum.documents)
                break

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

            chunk = " ".join(
                chunk.strip().split()
            )

            if len(chunk.split()) < 10:
                continue

            if len(chunk) < 40:
                continue

            all_chunks.append(
                (
                    chunk,
                    ContentTypeEnum.general,
                )
            )

    if not all_chunks:
        raise ValueError(
            "No valid chunks generated from document"
        )

    # ─────────────────────────────────────
    # 🔥 REQUIRED FOR DYNAMIC SOURCES
    # ─────────────────────────────────────

    return {
        "chunks": all_chunks,
        "sections": sections,
        "document_text": cleaned,
        "chunk_count": len(all_chunks),
        "section_count": len(sections),
    }

# ── Job management helpers ─────────────────────────────────────────────────────
async def create_ingestion_job(
    document_id: int,
    client_id: str,
    db: AsyncSession,
) -> IngestionJob:

    if not document_id:
        raise ValueError("document_id is required")

    if not client_id:
        raise ValueError("client_id is required")

    # 🔒 Lock document row (prevents race condition)
    document = await db.get(
        Document,
        document_id,
        with_for_update=True
    )

    if not document:
        raise ValueError("Document not found")

    # ── Prevent duplicate active jobs ─────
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
        .with_for_update(skip_locked=True)
    )

    existing_job = result.scalar_one_or_none()

    if existing_job:
        return existing_job

    # ── Create job ─────────────────────────
    job = IngestionJob(
        document_id=document_id,
        client_id=client_id,
        status=IngestionStatus.queued,
        attempt=0,
    )

    db.add(job)
    await db.flush()   # ✅ KEEP THIS

    # ── Enqueue job ────────────────────────
    try:
        redis = await get_redis_pool()

        await asyncio.wait_for(
            redis.enqueue_job(
                "process_document",
                str(job.id),
                client_id,
            ),
            timeout=10,
        )

    except Exception as e:
        # ❌ No commit here
        job.status = IngestionStatus.failed
        job.last_error = f"enqueue_failed: {str(e)}"

        await db.flush()
        raise RuntimeError("Failed to enqueue ingestion job") from e

    # ❌ REMOVE COMMIT COMPLETELY

    return job

async def get_latest_job(
    document_id: int,
    db: AsyncSession,
) -> IngestionJob | None:
    """
    Returns the most recent ingestion job for a document.

    ✔ Deterministic ordering
    ✔ Timeout protected
    ✔ Production-safe logging
    """

    if not document_id:
        raise ValueError("document_id is required")

    try:
        result = await asyncio.wait_for(
            db.execute(
                select(IngestionJob)
                .where(
                    IngestionJob.document_id == document_id
                )
                .order_by(
                    IngestionJob.queued_at.desc(),
                    IngestionJob.id.desc(),
                )
                .limit(1)
            ),
            timeout=5,
        )

        return result.scalar_one_or_none()

    except asyncio.TimeoutError:
        logger.error(
            "get_latest_job_timeout",
            extra={"document_id": document_id},
        )
        return None

    except Exception:
        logger.exception(
            "get_latest_job_failed",
            extra={"document_id": document_id},
        )
        return None

async def embed_chunk(ctx, job_id: str, chunk_id: int) -> None:
    """
    ELITE+++ FINAL VERSION (Gemini Embeddings)

    ✔ Fully idempotent
    ✔ Version-aware (CRITICAL)
    ✔ Retry-safe
    ✔ Skips stale / deleted chunks
    ✔ Avoids empty content processing
    ✔ Vector metadata complete
    ✔ Deterministic ID (HASH-BASED)
    ✔ Namespace-safe (multi-tenant)
    ✔ Timeout protected
    ✔ DB consistency guaranteed
    ✔ Batch-safe retry handling
    """

    import hashlib

    MAX_RETRIES = 3
    EMBED_TIMEOUT = 30
    VECTOR_TIMEOUT = 60

    async with AsyncSessionLocal() as db:
        chunk = await db.get(DocumentChunk, chunk_id)

        # ── HARD SAFETY CHECKS ─────────────────────────────

        if not chunk:
            return

        if getattr(chunk, "deleted_at", None) is not None:
            return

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

        # 🔴 Version safety (CRITICAL)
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
            # ─────────────────────────────────────
            # 🔥 NORMALIZE CONTENT (IMPORTANT)
            # ─────────────────────────────────────
            normalized = " ".join(chunk.content.strip().split())

            # ─────────────────────────────────────
            # 🔥 EMBEDDING (SAFE)
            # ─────────────────────────────────────
            vectors = await asyncio.wait_for(
                asyncio.to_thread(embed_texts, [normalized]),
                timeout=EMBED_TIMEOUT
            )

            if not vectors or not vectors[0]:
                raise ValueError("Empty embedding vector")

            vector = vectors[0]

            # ─────────────────────────────────────
            # 🔥 STABLE DETERMINISTIC ID (CRITICAL)
            # ─────────────────────────────────────
            hash_part = hashlib.sha256(normalized.encode()).hexdigest()[:12]
            eid = f"{chunk.document_id}:{hash_part}:{doc_version}"

            chunk.embedding_id = eid

            # ─────────────────────────────────────
            # 🔥 MULTI-TENANT NAMESPACE (CRITICAL)
            # ─────────────────────────────────────
            namespace = f"client_{chunk.client_id}"

            # ─────────────────────────────────────
            # 🔥 VECTOR INSERT
            # ─────────────────────────────────────
            await asyncio.wait_for(
                vector_store.add(
                    namespace,
                    [vector],
                    [eid],
                    [{
                        "embedding_id": eid,
                        "document_id": chunk.document_id,
                        "client_id": chunk.client_id,
                        "content_type": getattr(chunk.content_type, "value", "general"),
                        "document_version": doc_version,
                        "chunk_index": chunk.chunk_index,
                        "embedding_model": "gemini-embedding-001",
                        "is_critical": getattr(chunk.content_type, "value", "") in {"pricing", "contact", "documents"},
                    }]
                ),
                timeout=VECTOR_TIMEOUT
            )

            # ─────────────────────────────────────
            # ✅ SUCCESS STATE
            # ─────────────────────────────────────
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

        # ─────────────────────────────────────
        # 💾 PERSIST
        # ─────────────────────────────────────
        await db.commit()


async def recover_failed_chunks(redis) -> int:
    """
    ELITE+++ FINAL (FULLY HARDENED)

    ✔ No N+1 queries
    ✔ No retry storm
    ✔ Non-blocking (no heavy sleeps)
    ✔ Redis failure resilient
    ✔ Version-safe
    ✔ Multi-tenant safe
    ✔ Queue-safe throttling
    ✔ Observability enhanced
    ✔ Processing state cleaned before retry
    """

    import asyncio
    from collections import defaultdict

    REQUEUE_LIMIT = 100
    THROTTLE_DELAY = 0.01
    MAX_RETRIES = 3
    REQUEUE_TTL = 60

    async with AsyncSessionLocal() as db:

        # ─────────────────────────────────────
        # 🔍 Fetch failed chunks (better ordering)
        # ─────────────────────────────────────
        result = await db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.embedding_status == "failed",
                DocumentChunk.retry_count < MAX_RETRIES,
                DocumentChunk.deleted_at.is_(None),
            )
            .order_by(
                DocumentChunk.retry_count.asc(),
                DocumentChunk.id.asc()
            )
            .limit(REQUEUE_LIMIT)
        )

        chunks = result.scalars().all()

        if not chunks:
            logger.info("recover_failed_chunks_empty", extra={"limit": REQUEUE_LIMIT})
            return 0

        # ─────────────────────────────────────
        # 🔥 BULK FETCH DOCUMENT VERSIONS
        # ─────────────────────────────────────
        doc_ids = {c.document_id for c in chunks}

        doc_versions = {
            row.id: row.version
            for row in (
                await db.execute(
                    select(Document.id, Document.version)
                    .where(Document.id.in_(doc_ids))
                )
            ).all()
        }

        requeued = 0
        attempted = len(chunks)
        skipped = 0
        error_counts = defaultdict(int)

        for chunk in chunks:
            try:
                # ─────────────────────────────────
                # 🔴 HARD SAFETY CHECKS
                # ─────────────────────────────────
                if not chunk:
                    skipped += 1
                    continue

                if getattr(chunk, "deleted_at", None) is not None:
                    skipped += 1
                    continue

                if not chunk.content or not chunk.content.strip():
                    skipped += 1
                    continue

                if chunk.embedding_status == "indexed" and chunk.embedding_id:
                    skipped += 1
                    continue

                # ─────────────────────────────────
                # 🔴 VERSION SAFETY
                # ─────────────────────────────────
                doc_v = getattr(chunk, "document_version", None)
                idx_v = getattr(chunk, "index_version", doc_v)

                if doc_v is not None and idx_v is not None and doc_v != idx_v:
                    skipped += 1
                    continue

                latest_v = doc_versions.get(chunk.document_id)
                if latest_v is not None and doc_v != latest_v:
                    skipped += 1
                    continue

                # ─────────────────────────────────
                # 🔴 REDIS ANTI-DUPLICATE
                # ─────────────────────────────────
                key = f"requeue:chunk:{chunk.id}"

                try:
                    set_ok = await redis.set(key, "1", ex=REQUEUE_TTL, nx=True)
                except Exception:
                    logger.warning(
                        "redis_set_failed",
                        extra={"chunk_id": chunk.id}
                    )
                    set_ok = True  # 🔥 fallback: allow enqueue

                if not set_ok:
                    skipped += 1
                    continue

                # ─────────────────────────────────
                # 🔴 CLEAN STATE BEFORE RETRY
                # ─────────────────────────────────
                chunk.processing_error = None

                # ─────────────────────────────────
                # 🔴 LIGHT NON-BLOCKING DELAY
                # ─────────────────────────────────
                await asyncio.sleep(0.001)

                # ─────────────────────────────────
                # 🔴 ENQUEUE JOB
                # ─────────────────────────────────
                namespace = f"client_{chunk.client_id}"

                await asyncio.wait_for(
                    redis.enqueue_job(
                        "embed_chunk",
                        str(chunk.document_id),
                        chunk.id,
                        namespace=namespace,
                    ),
                    timeout=5
                )

                requeued += 1

            except asyncio.TimeoutError:
                error_counts["timeout"] += 1
                logger.error(
                    "recover_enqueue_timeout",
                    extra={
                        "chunk_id": chunk.id,
                        "document_id": chunk.document_id,
                        "retry_count": chunk.retry_count,
                    }
                )

            except Exception as e:
                error_counts[str(e)] += 1
                logger.error(
                    "recover_enqueue_failed",
                    extra={
                        "chunk_id": chunk.id,
                        "document_id": chunk.document_id,
                        "retry_count": chunk.retry_count,
                        "error": str(e),
                    }
                )

            # ─────────────────────────────────
            # 🔵 GLOBAL THROTTLE
            # ─────────────────────────────────
            await asyncio.sleep(THROTTLE_DELAY)

        # ─────────────────────────────────────
        # 🔥 FINAL LOGGING
        # ─────────────────────────────────────
        logger.info(
            "recover_failed_chunks_done",
            extra={
                "requeued": requeued,
                "attempted": attempted,
                "skipped": skipped,
                "errors": dict(error_counts),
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
    from collections import Counter

    start_time = time.time()
    job = None
    document = None

    try:
        # ─────────────────────────────────────
        # 🔒 LOCK JOB
        # ─────────────────────────────────────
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

        # ─────────────────────────────────────
        # 📄 FETCH DOCUMENT
        # ─────────────────────────────────────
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


        import os

        if not document.file_url:
            raise ValueError("Document file_url missing")

        response = requests.get(document.file_url, timeout=20)

        if response.status_code != 200:
            raise ValueError("Failed to download document")

        ext = Path(document.filename).suffix or ".txt"

        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(response.content)
            source_path = Path(tmp.name)

        try:
            chunk_texts = await asyncio.wait_for(
                loop.run_in_executor(None, partial(_parse_and_chunk, source_path)),
                timeout=60
            )
        finally:
            try:
                os.remove(str(source_path))
            except Exception:
                logger.warning("temp_file_cleanup_failed")

        # ─────────────────────────────────────
        # 🔥 CHUNK BUILD + DEDUP
        # ─────────────────────────────────────
        chunk_rows = []
        seen_hashes = set()

        for content, ctype in chunk_texts:
            normalized = " ".join(content.split())
            if not normalized:
                continue

            chunk_hash = hashlib.sha256(
                f"{ctype.value}::{normalized}".encode()
            ).hexdigest()

            if chunk_hash in seen_hashes:
                continue
            seen_hashes.add(chunk_hash)

            chunk = DocumentChunk(
                document_id=job.document_id,
                client_id=job.client_id,
                chunk_index=len(chunk_rows),
                chunk_hash=chunk_hash,
                content=normalized,
                token_count=count_tokens(normalized),
                content_type=ctype,
                embedding_model="gemini-embedding-001",
                embedding_status="pending",
                retry_count=0,
                index_version=document.version,
                document_version=document.version,
            )

            db.add(chunk)
            chunk_rows.append(chunk)

        if not chunk_rows:
            raise ValueError("No valid chunks after filtering")

        job.total_chunks = len(chunk_rows)
        job.processed_chunks = 0

        dist = Counter([c.value for _, c in chunk_texts])
        logger.info("ingestion_distribution", extra={"distribution": dict(dist)})

        await db.commit()

        # ─────────────────────────────────────
        # 🔥 EMBEDDING PHASE
        # ─────────────────────────────────────
        job.status = IngestionStatus.embedding
        await db.flush()

        namespace = f"client_{job.client_id}"

        for batch_start in range(0, len(chunk_rows), _EMBED_BATCH_SIZE):

            batch_rows = chunk_rows[batch_start: batch_start + _EMBED_BATCH_SIZE]
            texts = [c.content for c in batch_rows]

            # ── EMBEDDING ─────────────────────
            try:
                vectors = await asyncio.wait_for(
                    asyncio.to_thread(embed_texts, texts),
                    timeout=30
                )

                if not vectors or len(vectors) != len(batch_rows):
                    raise ValueError("Embedding mismatch")

            except Exception as e:
                for row in batch_rows:
                    row.embedding_status = "failed"
                    row.retry_count += 1
                    row.processing_error = str(e)

                await db.flush()
                continue

            # ── BUILD IDS ─────────────────────
            batch_ids = []
            metadata = []

            for row in batch_rows:
                eid = f"{job.document_id}:{row.chunk_hash}:{row.document_version}"
                row.embedding_id = eid
                batch_ids.append(eid)

                metadata.append({
                    "embedding_id": eid,
                    "document_id": job.document_id,
                    "client_id": job.client_id,
                    "content_type": row.content_type.value,
                    "document_version": document.version,
                    "is_critical": row.content_type in {
                        ContentTypeEnum.pricing,
                        ContentTypeEnum.contact,
                        ContentTypeEnum.documents
                    }
                })

            # ── VECTOR INSERT (SAFE RETRY) ─────
            success = False
            for attempt in range(3):
                try:
                    await asyncio.wait_for(
                        vector_store.add(namespace, vectors, batch_ids, metadata),
                        timeout=60
                    )
                    success = True
                    break
                except Exception as e:
                    if attempt == 2:
                        for row in batch_rows:
                            row.embedding_status = "failed"
                            row.retry_count += 1
                            row.processing_error = str(e)

                        await db.flush()
                    else:
                        await asyncio.sleep(1)

            if not success:
                continue

            # ── SUCCESS MARK ──────────────────
            for row in batch_rows:
                row.embedding_status = "indexed"
                row.embedding_created_at = utcnow()

            job.processed_chunks += len(batch_rows)

            await db.flush()
            await asyncio.sleep(0.01)

        # ─────────────────────────────────────
        # 🔥 FAILURE GUARD
        # ─────────────────────────────────────
        if job.processed_chunks == 0:
            raise ValueError("All embedding batches failed")

        failed_chunks = sum(
            1 for c in chunk_rows if c.embedding_status == "failed"
        )

        logger.info(
            "embedding_summary",
            extra={"success": job.processed_chunks, "failed": failed_chunks}
        )

        # ─────────────────────────────────────
        # 🔥 INDEXING PHASE
        # ─────────────────────────────────────
        job.status = IngestionStatus.indexing
        await db.flush()

        await db.execute(
            update(DocumentChunk)
            .where(
                DocumentChunk.document_id == job.document_id,
                DocumentChunk.document_version < document.version
            )
            .values(deleted_at=utcnow())
        )

        # ── SAFE VECTOR DELETE ───────────────
        try:
            await vector_store.delete_by_filter(
                namespace,
                {
                    "document_id": job.document_id,
                    "document_version <": document.version
                }
            )

        except Exception:
            logger.warning("vector_delete_operator_failed, fallback to manual")

            try:
                old_ids = await vector_store.get_ids_by_filter(
                    namespace,
                    {
                        "document_id": job.document_id,
                        "document_version <": document.version
                    }
                )

                if old_ids:
                    await vector_store.delete(namespace, old_ids)

            except Exception:
                logger.error("vector_delete_fallback_failed", extra={"job_id": job_id})

        await db.commit()

        # ─────────────────────────────────────
        # 🔥 FINALIZE
        # ─────────────────────────────────────
        job.status = IngestionStatus.done
        job.finished_at = utcnow()

        document.status = DocumentStatus.ready
        document.chunk_count = job.processed_chunks
        document.processed_at = utcnow()

        await db.commit()

        logger.info(
            "ingestion_complete",
            extra={
                "job_id": job_id,
                "chunks": job.processed_chunks,
                "failed": failed_chunks,
                "time": round(time.time() - start_time, 2),
            }
        )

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
#
# async def run_ingestion_job(
#     job_id: str,
#     db: AsyncSession,
#     reranker=None,
# ) -> IngestionJob:
#
#     import hashlib
#     from collections import Counter
#
#     start_time = time.time()
#     job = None
#     document = None
#
#     try:
#         # ─────────────────────────────────────
#         # 🔒 LOCK JOB
#         # ─────────────────────────────────────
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
#         # ─────────────────────────────────────
#         # 📄 FETCH DOCUMENT
#         # ─────────────────────────────────────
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
#
#         import os
#
#         if not document.file_url:
#             raise ValueError("Document file_url missing")
#
#         response = requests.get(document.file_url, timeout=20)
#
#         if response.status_code != 200:
#             raise ValueError("Failed to download document")
#
#         ext = Path(document.filename).suffix or ".txt"
#
#         with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
#             tmp.write(response.content)
#             source_path = Path(tmp.name)
#
#         try:
#             parsed_result = await asyncio.wait_for(
#                 loop.run_in_executor(
#                     None,
#                     partial(_parse_and_chunk, source_path)
#                 ),
#                 timeout=60
#             )
#
#             chunk_texts = parsed_result["chunks"]
#             sections = parsed_result["sections"]
#             definitions = (
#                 await DynamicSourceDefinitionService.get_active_definitions(
#                     db=db,
#                     client_id=document.client_id,
#                 )
#             )
#
#             if definitions:
#
#                 extracted_options = (
#                     StructuredOptionExtractor.extract(
#                         sections=sections,
#                         source_definitions=definitions,
#                     )
#                 )
#
#                 logger.info(
#                     "structured_options_extracted",
#                     extra={
#                         "document_id": document.id,
#                         "sources": len(extracted_options),
#                         "options": sum(
#                             len(v)
#                             for v in extracted_options.values()
#                         ),
#                     },
#                 )
#
#                 if extracted_options:
#                     await StructuredOptionService.replace_document_options(
#                         db=db,
#                         client_id=document.client_id,
#                         document_id=document.id,
#                         document_version=document.version,
#                         extracted_options=extracted_options,
#                     )
#         finally:
#             try:
#                 os.remove(str(source_path))
#             except Exception:
#                 logger.warning("temp_file_cleanup_failed")
#
#         if document.version > 1:
#             await db.execute(
#                 update(DocumentChunk)
#                 .where(
#                     DocumentChunk.document_id == document.id,
#                     DocumentChunk.deleted_at.is_(None),
#                     DocumentChunk.document_version < document.version,
#                 )
#                 .values(
#                     deleted_at=utcnow()
#                 )
#             )
#
#             await db.flush()
#         # ─────────────────────────────────────
#         # 🔥 CHUNK BUILD + DEDUP
#         # ─────────────────────────────────────
#         chunk_rows = []
#         seen_hashes = set()
#
#         for content, ctype in chunk_texts:
#             normalized = " ".join(content.split())
#             if not normalized:
#                 continue
#
#             chunk_hash = hashlib.sha256(
#                 f"{ctype.value}::{normalized}".encode()
#             ).hexdigest()
#
#             if chunk_hash in seen_hashes:
#                 continue
#             seen_hashes.add(chunk_hash)
#
#             chunk = DocumentChunk(
#                 document_id=job.document_id,
#                 client_id=job.client_id,
#                 chunk_index=len(chunk_rows),
#                 chunk_hash=chunk_hash,
#                 content=normalized,
#                 token_count=count_tokens(normalized),
#                 content_type=ctype,
#                 embedding_model="gemini-embedding-001",
#                 embedding_status="pending",
#                 retry_count=0,
#                 index_version=document.version,
#                 document_version=document.version,
#             )
#
#             db.add(chunk)
#             chunk_rows.append(chunk)
#
#         if not chunk_rows:
#             raise ValueError("No valid chunks after filtering")
#
#         job.total_chunks = len(chunk_rows)
#         job.processed_chunks = 0
#
#         dist = Counter([c.value for _, c in chunk_texts])
#         logger.info("ingestion_distribution", extra={"distribution": dict(dist)})
#
#         await db.commit()
#
#         # ─────────────────────────────────────
#         # 🔥 EMBEDDING PHASE
#         # ─────────────────────────────────────
#         job.status = IngestionStatus.embedding
#         await db.flush()
#
#         namespace = f"client_{job.client_id}"
#
#         for batch_start in range(0, len(chunk_rows), _EMBED_BATCH_SIZE):
#
#             batch_rows = chunk_rows[batch_start: batch_start + _EMBED_BATCH_SIZE]
#             texts = [c.content for c in batch_rows]
#
#             # ── EMBEDDING ─────────────────────
#             try:
#                 vectors = await asyncio.wait_for(
#                     asyncio.to_thread(embed_texts, texts),
#                     timeout=30
#                 )
#
#                 if not vectors or len(vectors) != len(batch_rows):
#                     raise ValueError("Embedding mismatch")
#
#             except Exception as e:
#                 for row in batch_rows:
#                     row.embedding_status = "failed"
#                     row.retry_count += 1
#                     row.processing_error = str(e)
#
#                 await db.flush()
#                 continue
#
#             # ── BUILD IDS ─────────────────────
#             batch_ids = []
#             metadata = []
#
#             for row in batch_rows:
#                 eid = f"{job.document_id}:{row.chunk_hash}:{row.document_version}"
#                 row.embedding_id = eid
#                 batch_ids.append(eid)
#
#                 metadata.append({
#                     "embedding_id": eid,
#                     "document_id": job.document_id,
#                     "client_id": job.client_id,
#                     "content_type": row.content_type.value,
#                     "document_version": document.version,
#                     "is_critical": row.content_type in {
#                         ContentTypeEnum.pricing,
#                         ContentTypeEnum.contact,
#                         ContentTypeEnum.documents
#                     }
#                 })
#
#             # ── VECTOR INSERT (SAFE RETRY) ─────
#             success = False
#             for attempt in range(3):
#                 try:
#                     await asyncio.wait_for(
#                         vector_store.add(namespace, vectors, batch_ids, metadata),
#                         timeout=60
#                     )
#                     success = True
#                     break
#                 except Exception as e:
#                     if attempt == 2:
#                         for row in batch_rows:
#                             row.embedding_status = "failed"
#                             row.retry_count += 1
#                             row.processing_error = str(e)
#
#                         await db.flush()
#                     else:
#                         await asyncio.sleep(1)
#
#             if not success:
#                 continue
#
#             # ── SUCCESS MARK ──────────────────
#             for row in batch_rows:
#                 row.embedding_status = "indexed"
#                 row.embedding_created_at = utcnow()
#
#             job.processed_chunks += len(batch_rows)
#
#             await db.flush()
#             await asyncio.sleep(0.01)
#
#         # ─────────────────────────────────────
#         # 🔥 FAILURE GUARD
#         # ─────────────────────────────────────
#         if job.processed_chunks == 0:
#             raise ValueError("All embedding batches failed")
#
#         failed_chunks = sum(
#             1 for c in chunk_rows if c.embedding_status == "failed"
#         )
#
#         logger.info(
#             "embedding_summary",
#             extra={"success": job.processed_chunks, "failed": failed_chunks}
#         )
#
#         # ─────────────────────────────────────
#         # 🔥 INDEXING PHASE
#         # ─────────────────────────────────────
#         job.status = IngestionStatus.indexing
#         await db.flush()
#
#         # ── SAFE VECTOR DELETE ───────────────
#         try:
#             await vector_store.delete_by_filter(
#                 namespace,
#                 {
#                     "document_id": job.document_id,
#                     "document_version <": document.version
#                 }
#             )
#
#         except Exception:
#             logger.warning("vector_delete_operator_failed, fallback to manual")
#
#             try:
#                 old_ids = await vector_store.get_ids_by_filter(
#                     namespace,
#                     {
#                         "document_id": job.document_id,
#                         "document_version <": document.version
#                     }
#                 )
#
#                 if old_ids:
#                     await vector_store.delete(namespace, old_ids)
#
#             except Exception:
#                 logger.error("vector_delete_fallback_failed", extra={"job_id": job_id})
#
#         await db.commit()
#
#         # ─────────────────────────────────────
#         # 🔥 FINALIZE
#         # ─────────────────────────────────────
#         job.status = IngestionStatus.done
#         job.finished_at = utcnow()
#
#         document.status = DocumentStatus.ready
#         document.chunk_count = job.processed_chunks
#         document.processed_at = utcnow()
#
#         await db.commit()
#
#         logger.info(
#             "ingestion_complete",
#             extra={
#                 "job_id": job_id,
#                 "chunks": job.processed_chunks,
#                 "failed": failed_chunks,
#                 "time": round(time.time() - start_time, 2),
#             }
#         )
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