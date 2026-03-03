"""Document ingestion pipeline for RAG."""

from __future__ import annotations

import asyncio
from functools import partial
from pathlib import Path

import pdfplumber
import structlog
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.db.models import Document, DocumentStatus, utcnow
from app.db.session import AsyncSessionLocal
from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store
from app.services.document_store import document_store
from app.utils.chunking import chunk_text
from app.utils.text import sanitize_text

logger = structlog.get_logger(__name__)

ALLOWED_TYPES = {".pdf", ".txt", ".html"}


def parse_document(path: Path) -> str:
    """Parse txt/html/pdf content into plain text."""
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_TYPES:
        raise ValueError("Unsupported file type")
    if suffix == ".pdf":
        with pdfplumber.open(path) as pdf:
            return "\n".join((page.extract_text() or "") for page in pdf.pages)
    if suffix == ".html":
        html = path.read_text(encoding="utf-8")
        return BeautifulSoup(html, "html.parser").get_text(" ")
    return path.read_text(encoding="utf-8")


async def ingest_document(document_id: int, client_id: str) -> int:
    """Ingest one document, updating DB status throughout."""
    async with AsyncSessionLocal() as db:
        doc = (
            await db.execute(
                select(Document).where(Document.id == document_id, Document.client_id == client_id)
            )
        ).scalar_one_or_none()
        if doc is None:
            return 0

        doc.status = DocumentStatus.processing
        doc.error_message = None
        await db.commit()

        try:
            path = document_store.tenant_dir(client_id) / doc.filename
            loop = asyncio.get_running_loop()
            raw_text = await loop.run_in_executor(None, partial(parse_document, path))
            cleaned = sanitize_text(raw_text, max_len=200000)
            chunks = chunk_text(cleaned, chunk_size=512, overlap=100)
            if not chunks:
                doc.status = DocumentStatus.failed
                doc.error_message = "No extractable text found"
                await db.commit()
                return 0

            vectors = await loop.run_in_executor(None, partial(embed_texts, chunks))
            await vector_store.add(client_id, vectors, chunks)

            doc.chunk_count = len(chunks)
            doc.status = DocumentStatus.ready
            doc.processed_at = utcnow()
            await db.commit()
            return len(chunks)
        except Exception as exc:
            logger.exception("document_ingestion_failed", client_id=client_id, document_id=document_id)
            doc.status = DocumentStatus.failed
            doc.error_message = str(exc)
            await db.commit()
            return 0


async def rebuild_client_index(client_id: str) -> None:
    """Rebuild a client vector index from active, ready documents."""
    await vector_store.reset_client(client_id)

    async with AsyncSessionLocal() as db:
        docs = (
            await db.execute(
                select(Document).where(
                    Document.client_id == client_id,
                    Document.deleted_at.is_(None),
                    Document.status == DocumentStatus.ready,
                )
            )
        ).scalars().all()

    chunks: list[str] = []
    for doc in docs:
        try:
            path = document_store.safe_path(client_id, doc.filename)
            loop = asyncio.get_running_loop()
            raw_text = await loop.run_in_executor(None, partial(parse_document, path))
            cleaned = sanitize_text(raw_text, max_len=200000)
            chunks.extend(chunk_text(cleaned, chunk_size=512, overlap=100))
        except Exception:
            logger.exception("document_rebuild_parse_failed", client_id=client_id, document_id=doc.id)

    if not chunks:
        return

    loop = asyncio.get_running_loop()
    vectors = await loop.run_in_executor(None, partial(embed_texts, chunks))
    await vector_store.add(client_id, vectors, chunks)
