from __future__ import annotations

import hashlib
import asyncio
import uuid
from functools import partial

import structlog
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

logger = structlog.get_logger(__name__)


def _chunk_document(source_path):
    parsed = parse_document(source_path)
    cleaned = sanitize_text(parsed, max_len=200_000)
    return chunk_text(cleaned, chunk_size=512, overlap=100)


def _classify_content_type(_: str) -> ContentTypeEnum:
    """Simple default classifier; can be replaced by intent/content heuristics later."""
    return ContentTypeEnum.general


async def create_ingestion_job(document_id: int, client_id: str, db: AsyncSession) -> IngestionJob:
    """Create a queued ingestion job for a document."""
    job = IngestionJob(
        document_id=document_id,
        client_id=client_id,
        status=IngestionStatus.queued,
    )
    db.add(job)
    await db.flush()
    return job


async def get_latest_job(document_id: int, db: AsyncSession) -> IngestionJob | None:
    """Return latest ingestion job for a document."""
    stmt = (
        select(IngestionJob)
        .where(IngestionJob.document_id == document_id)
        .order_by(IngestionJob.queued_at.desc(), IngestionJob.id.desc())
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def run_ingestion_job(job_id: str, db: AsyncSession) -> IngestionJob:
    """Run tracked ingestion pipeline for one job."""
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
        raise ValueError(f"Document not found for ingestion job: {job_id}")

    # Reset previous chunks for idempotent re-ingestion.
    await db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.document_id == job.document_id,
            DocumentChunk.client_id == job.client_id,
        )
    )

    try:
        # chunking
        job.status = IngestionStatus.chunking
        job.started_at = job.started_at or utcnow()
        job.worker_id = job.worker_id or "inline-worker"
        job.last_error = None
        document.status = DocumentStatus.processing
        document.error_message = None
        await db.flush()

        source_path = document_store.safe_path(job.client_id, document.filename)
        loop = asyncio.get_running_loop()
        chunk_texts = await loop.run_in_executor(None, partial(_chunk_document, source_path))

        if not chunk_texts:
            raise ValueError("No extractable text found")

        job.total_chunks = len(chunk_texts)
        job.processed_chunks = 0
        await db.flush()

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
            )
            db.add(chunk_row)
            chunk_rows.append(chunk_row)

        await db.flush()

        # embedding
        job.status = IngestionStatus.embedding
        await db.flush()

        vectors = await loop.run_in_executor(None, partial(embed_texts, chunk_texts))
        embedding_ids: list[str] = []
        for idx, chunk_row in enumerate(chunk_rows):
            embedding_id = f"{job.document_id}:{idx}:{uuid.uuid4().hex[:8]}"
            chunk_row.embedding_id = embedding_id
            embedding_ids.append(embedding_id)

        job.processed_chunks = len(chunk_rows)
        await db.flush()

        # indexing
        job.status = IngestionStatus.indexing
        await db.flush()

        # Store embedding_ids in FAISS metadata so retrieval can scope by embedding_id.
        await vector_store.add(job.client_id, vectors, embedding_ids)

        # done
        job.status = IngestionStatus.done
        job.finished_at = utcnow()

        document.status = DocumentStatus.ready
        document.chunk_count = len(chunk_rows)
        document.processed_at = utcnow()
        document.error_message = None

        await db.flush()
        return job

    except Exception as exc:
        logger.exception("ingestion_job_failed", job_id=job_id, client_id=job.client_id, document_id=job.document_id)
        job.attempt += 1
        job.last_error = str(exc)
        job.finished_at = utcnow()

        if job.attempt < job.max_attempts:
            job.status = IngestionStatus.queued
        else:
            job.status = IngestionStatus.failed
            document.status = DocumentStatus.failed
            document.error_message = str(exc)

        await db.flush()
        return job
