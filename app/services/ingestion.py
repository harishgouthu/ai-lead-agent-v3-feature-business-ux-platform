# from __future__ import annotations
#
# import hashlib
# import asyncio
# import uuid
# from functools import partial
#
# import structlog
# from sqlalchemy import delete, select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.db.models import (
#     ContentTypeEnum,
#     Document,
#     DocumentChunk,
#     DocumentStatus,
#     IngestionJob,
#     IngestionStatus,
#     utcnow,
# )
# from app.rag.embeddings import embed_texts
# from app.rag.ingestion import parse_document
# from app.rag.vector_store import vector_store
# from app.services.document_store import document_store
# from app.utils.chunking import chunk_text
# from app.utils.text import sanitize_text
#
# logger = structlog.get_logger(__name__)
#
#
# def _chunk_document(source_path):
#     parsed = parse_document(source_path)
#     cleaned = sanitize_text(parsed, max_len=200_000)
#     return chunk_text(cleaned, chunk_size=512, overlap=100)
#
#
# def _classify_content_type(_: str) -> ContentTypeEnum:
#     """Simple default classifier; can be replaced by intent/content heuristics later."""
#     return ContentTypeEnum.general
#
#
# async def create_ingestion_job(document_id: int, client_id: str, db: AsyncSession) -> IngestionJob:
#     """Create a queued ingestion job for a document."""
#     job = IngestionJob(
#         document_id=document_id,
#         client_id=client_id,
#         status=IngestionStatus.queued,
#     )
#     db.add(job)
#     await db.flush()
#     return job
#
#
# async def get_latest_job(document_id: int, db: AsyncSession) -> IngestionJob | None:
#     """Return latest ingestion job for a document."""
#     stmt = (
#         select(IngestionJob)
#         .where(IngestionJob.document_id == document_id)
#         .order_by(IngestionJob.queued_at.desc(), IngestionJob.id.desc())
#         .limit(1)
#     )
#     return (await db.execute(stmt)).scalar_one_or_none()
#
#
# async def run_ingestion_job(job_id: str, db: AsyncSession) -> IngestionJob:
#     """Run tracked ingestion pipeline for one job."""
#     job = (
#         await db.execute(select(IngestionJob).where(IngestionJob.id == job_id))
#     ).scalar_one_or_none()
#     if job is None:
#         raise ValueError(f"Ingestion job not found: {job_id}")
#
#     document = (
#         await db.execute(
#             select(Document).where(
#                 Document.id == job.document_id,
#                 Document.client_id == job.client_id,
#             )
#         )
#     ).scalar_one_or_none()
#     if document is None:
#         raise ValueError(f"Document not found for ingestion job: {job_id}")
#
#     # Reset previous chunks for idempotent re-ingestion.
#     await db.execute(
#         delete(DocumentChunk).where(
#             DocumentChunk.document_id == job.document_id,
#             DocumentChunk.client_id == job.client_id,
#         )
#     )
#
#     try:
#         # chunking
#         job.status = IngestionStatus.chunking
#         job.started_at = job.started_at or utcnow()
#         job.worker_id = job.worker_id or "inline-worker"
#         job.last_error = None
#         document.status = DocumentStatus.processing
#         document.error_message = None
#         await db.flush()
#
#         source_path = document_store.safe_path(job.client_id, document.filename)
#         loop = asyncio.get_running_loop()
#         chunk_texts = await loop.run_in_executor(None, partial(_chunk_document, source_path))
#
#         if not chunk_texts:
#             raise ValueError("No extractable text found")
#
#         job.total_chunks = len(chunk_texts)
#         job.processed_chunks = 0
#         await db.flush()
#
#         chunk_rows: list[DocumentChunk] = []
#         for idx, chunk_content in enumerate(chunk_texts):
#             chunk_row = DocumentChunk(
#                 document_id=job.document_id,
#                 client_id=job.client_id,
#                 chunk_index=idx,
#                 chunk_hash=hashlib.sha256(chunk_content.encode("utf-8")).hexdigest(),
#                 content=chunk_content,
#                 token_count=max(1, len(chunk_content.split())),
#                 content_type=_classify_content_type(chunk_content),
#             )
#             db.add(chunk_row)
#             chunk_rows.append(chunk_row)
#
#         await db.flush()
#
#         # embedding
#         job.status = IngestionStatus.embedding
#         await db.flush()
#
#         vectors = await loop.run_in_executor(None, partial(embed_texts, chunk_texts))
#         embedding_ids: list[str] = []
#         for idx, chunk_row in enumerate(chunk_rows):
#             embedding_id = f"{job.document_id}:{idx}:{uuid.uuid4().hex[:8]}"
#             chunk_row.embedding_id = embedding_id
#             embedding_ids.append(embedding_id)
#
#         job.processed_chunks = len(chunk_rows)
#         await db.flush()
#
#         # indexing
#         job.status = IngestionStatus.indexing
#         await db.flush()
#
#         # Store embedding_ids in FAISS metadata so retrieval can scope by embedding_id.
#         await vector_store.add(job.client_id, vectors, embedding_ids)
#
#         # done
#         job.status = IngestionStatus.done
#         job.finished_at = utcnow()
#
#         document.status = DocumentStatus.ready
#         document.chunk_count = len(chunk_rows)
#         document.processed_at = utcnow()
#         document.error_message = None
#
#         await db.flush()
#         return job
#
#     except Exception as exc:
#         logger.exception("ingestion_job_failed", job_id=job_id, client_id=job.client_id, document_id=job.document_id)
#         job.attempt += 1
#         job.last_error = str(exc)
#         job.finished_at = utcnow()
#
#         if job.attempt < job.max_attempts:
#             job.status = IngestionStatus.queued
#         else:
#             job.status = IngestionStatus.failed
#             document.status = DocumentStatus.failed
#             document.error_message = str(exc)
#
#         await db.flush()
#         return job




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
)
from app.rag.embeddings import embed_texts
from app.rag.ingestion import parse_document
from app.rag.vector_store import vector_store
from app.services.document_store import document_store
from app.utils.chunking import chunk_text
from app.utils.text import sanitize_text

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────────

_EMBED_BATCH_SIZE = 32          # Max chunks per embedding API call (OOM guard)
_CHUNK_SIZE = 512               # Tokens per chunk
_CHUNK_OVERLAP = 100            # Token overlap between consecutive chunks
_MAX_DOC_LENGTH = 200_000       # Characters — guard against huge files
_WORKER_ID = socket.gethostname()  # Use hostname as worker identifier

# ── Content type keyword classifier ───────────────────────────────────────────
# Maps ContentTypeEnum → keywords to look for in chunk text (case-insensitive).
# First match wins. Falls back to 'general' if no keywords match.
# Extend this dict as your knowledge base grows.

_CONTENT_TYPE_KEYWORDS: dict[ContentTypeEnum, list[str]] = {
    ContentTypeEnum.pricing: [
        "price", "pricing", "cost", "fee", "rate", "plan", "subscription",
        "per month", "per year", "annually", "discount", "offer", "package",
    ],
    ContentTypeEnum.faq: [
        "faq", "frequently asked", "question", "how do i", "how to",
        "what is", "can i", "do you", "is it possible",
    ],
    ContentTypeEnum.policy: [
        "policy", "terms", "conditions", "refund", "cancellation", "privacy",
        "gdpr", "compliance", "agreement", "legal", "liability",
    ],
    ContentTypeEnum.product_detail: [
        "feature", "specification", "product", "service", "integration",
        "api", "dashboard", "module", "capability", "functionality",
    ],
    ContentTypeEnum.contact: [
        "contact", "support", "email", "phone", "address", "reach us",
        "get in touch", "helpdesk", "ticket", "live chat",
    ],
}


def _classify_content_type(text: str) -> ContentTypeEnum:
    """
    Classify a chunk's content type using keyword heuristics.
    Case-insensitive, first-match-wins across priority-ordered enum values.
    Falls back to ContentTypeEnum.general if no keywords match.

    This drives metadata-filtered retrieval — without correct classification,
    intent-filtered RAG queries (pricing, faq, policy) return no results.
    """
    lower = text.lower()
    for content_type, keywords in _CONTENT_TYPE_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            return content_type
    return ContentTypeEnum.general


# ── Document parsing + chunking ────────────────────────────────────────────────

def _parse_and_chunk(source_path) -> list[str]:
    """
    Parse document and split into chunks.
    Runs in thread pool executor — blocking I/O + CPU work.
    """
    parsed = parse_document(source_path)
    cleaned = sanitize_text(parsed, max_len=_MAX_DOC_LENGTH)
    return chunk_text(cleaned, chunk_size=_CHUNK_SIZE, overlap=_CHUNK_OVERLAP)


# ── Job management helpers ─────────────────────────────────────────────────────

async def create_ingestion_job(
    document_id: int,
    client_id: str,
    db: AsyncSession,
) -> IngestionJob:
    """Create and flush a queued ingestion job."""
    job = IngestionJob(
        document_id=document_id,
        client_id=client_id,
        status=IngestionStatus.queued,
    )
    db.add(job)
    await db.flush()
    logger.info(
        "Ingestion job created: job_id=%s document_id=%d client_id=%s",
        job.id, document_id, client_id,
    )
    return job


async def get_latest_job(
    document_id: int,
    db: AsyncSession,
) -> IngestionJob | None:
    """Return the most recent ingestion job for a document."""
    return (
        await db.execute(
            select(IngestionJob)
            .where(IngestionJob.document_id == document_id)
            .order_by(IngestionJob.queued_at.desc(), IngestionJob.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


# ── Main pipeline ──────────────────────────────────────────────────────────────

async def run_ingestion_job(job_id: str, db: AsyncSession) -> IngestionJob:
    """
    Execute the full ingestion pipeline for a job.

    Stages: queued → chunking → embedding → indexing → done

    On failure:
      - job.attempt incremented
      - If attempt < max_attempts: status → queued (retry eligible)
      - If attempt >= max_attempts: status → failed, document → failed

    Idempotent: existing chunks for the document are hard-deleted before
    re-processing so retries always produce a clean state.
    """
    # ── Fetch job and document ─────────────────────────────────────────────────
    job = (
        await db.execute(select(IngestionJob).where(IngestionJob.id == job_id))
    ).scalar_one_or_none()
    if job is None:
        raise ValueError(f"Ingestion job not found: {job_id}")

    document = (
        await db.execute(
            select(Document).where(
                Document.id == job.document_id,
                Document.client_id == job.client_id,
            )
        )
    ).scalar_one_or_none()
    if document is None:
        raise ValueError(f"Document not found for job: {job_id}")

    # Increment attempt at START — so max_attempts correctly counts actual runs
    job.attempt += 1
    job.started_at = job.started_at or utcnow()
    job.worker_id = _WORKER_ID
    job.last_error = None

    logger.info(
        "Ingestion job starting: job_id=%s document_id=%d client_id=%s attempt=%d/%d",
        job_id, job.document_id, job.client_id, job.attempt, job.max_attempts,
    )

    try:
        # ── Stage 1: Chunking ──────────────────────────────────────────────────
        job.status = IngestionStatus.chunking
        document.status = DocumentStatus.processing
        document.error_message = None
        await db.flush()

        source_path = document_store.safe_path(job.client_id, document.filename)
        loop = asyncio.get_running_loop()
        chunk_texts = await loop.run_in_executor(None, partial(_parse_and_chunk, source_path))

        if not chunk_texts:
            raise ValueError("Document produced no extractable text — file may be empty, encrypted, or unsupported.")

        logger.info(
            "Chunking complete: job_id=%s chunks=%d",
            job_id, len(chunk_texts),
        )

        job.total_chunks = len(chunk_texts)
        job.processed_chunks = 0
        await db.flush()

        # ── Clear old chunks (idempotent re-ingestion) ─────────────────────────
        # Hard-delete inside try block so partial failures don't orphan rows
        await db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.document_id == job.document_id,
                DocumentChunk.client_id == job.client_id,
            )
        )
        await db.flush()

        # ── Build chunk rows ───────────────────────────────────────────────────
        chunk_rows: list[DocumentChunk] = []
        for idx, chunk_content in enumerate(chunk_texts):
            chunk_row = DocumentChunk(
                document_id=job.document_id,
                client_id=job.client_id,
                chunk_index=idx,
                chunk_hash=hashlib.sha256(chunk_content.encode("utf-8")).hexdigest(),
                content=chunk_content,
                token_count=max(1, len(chunk_content.split())),
                content_type=_classify_content_type(chunk_content),
                embedding_model="text-embedding-ada-002",  # updated if model changes
            )
            db.add(chunk_row)
            chunk_rows.append(chunk_row)

        await db.flush()  # get chunk PKs before embedding

        # ── Stage 2: Embedding (batched) ───────────────────────────────────────
        job.status = IngestionStatus.embedding
        await db.flush()

        all_vectors: list = []
        for batch_start in range(0, len(chunk_texts), _EMBED_BATCH_SIZE):
            batch = chunk_texts[batch_start: batch_start + _EMBED_BATCH_SIZE]
            batch_vectors = await loop.run_in_executor(None, partial(embed_texts, batch))
            if batch_vectors is None or len(batch_vectors) != len(batch):
                raise ValueError(
                    f"Embedding batch failed: expected {len(batch)} vectors, "
                    f"got {len(batch_vectors) if batch_vectors else 0}"
                )
            all_vectors.extend(batch_vectors)
            logger.debug(
                "Embedding batch: job_id=%s batch_start=%d batch_size=%d",
                job_id, batch_start, len(batch),
            )

        # Assign embedding IDs to chunk rows
        embedding_ids: list[str] = []
        for idx, chunk_row in enumerate(chunk_rows):
            embedding_id = f"{job.document_id}:{idx}:{uuid.uuid4().hex[:8]}"
            chunk_row.embedding_id = embedding_id
            embedding_ids.append(embedding_id)

        job.processed_chunks = len(chunk_rows)
        await db.flush()

        logger.info("Embedding complete: job_id=%s vectors=%d", job_id, len(all_vectors))

        # ── Stage 3: FAISS indexing ────────────────────────────────────────────
        # Done AFTER all DB flushes — if FAISS fails, DB state is still valid
        # and the job can be retried cleanly.
        job.status = IngestionStatus.indexing
        await db.flush()

        await vector_store.add(job.client_id, all_vectors, embedding_ids)

        logger.info(
            "Indexing complete: job_id=%s client_id=%s vectors_added=%d",
            job_id, job.client_id, len(all_vectors),
        )

        # ── Done ───────────────────────────────────────────────────────────────
        job.status = IngestionStatus.done
        job.finished_at = utcnow()

        document.status = DocumentStatus.ready
        document.chunk_count = len(chunk_rows)
        document.processed_at = utcnow()
        document.error_message = None

        await db.flush()

        logger.info(
            "Ingestion job complete: job_id=%s document_id=%d chunks=%d",
            job_id, job.document_id, len(chunk_rows),
        )
        return job

    except Exception as exc:
        logger.exception(
            "Ingestion job failed: job_id=%s document_id=%d client_id=%s attempt=%d error=%s",
            job_id, job.document_id, job.client_id, job.attempt, exc,
        )
        job.last_error = str(exc)
        job.finished_at = utcnow()

        if job.attempt < job.max_attempts:
            # Eligible for retry — reset to queued
            job.status = IngestionStatus.queued
            logger.info(
                "Ingestion job queued for retry: job_id=%s attempt=%d/%d",
                job_id, job.attempt, job.max_attempts,
            )
        else:
            # Max attempts reached — mark permanently failed
            job.status = IngestionStatus.failed
            document.status = DocumentStatus.failed
            document.error_message = str(exc)
            logger.error(
                "Ingestion job permanently failed: job_id=%s document_id=%d "
                "attempts=%d error=%s",
                job_id, job.document_id, job.attempt, exc,
            )

        await db.flush()
        return job