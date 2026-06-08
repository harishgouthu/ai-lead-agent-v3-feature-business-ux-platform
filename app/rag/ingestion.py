from __future__ import annotations

"""
rag/ingestion.py — Document Ingestion Pipeline

Parses, chunks, embeds, and indexes documents for RAG retrieval.

Functions:
  parse_document(path)           — Sync: parse PDF/HTML/TXT → plain text
  ingest_document(doc_id, db)    — Async: full pipeline for one document
  rebuild_client_index(client_id) — Async: rebuild full vector index from DB

Called by:
  workers/ingestion_worker.py → ingest_document()
  routers/documents.py        → rebuild_client_index() (admin action)

Design notes:
  - All CPU-bound work (parse, embed) runs in thread pool executor
  - DB session is closed BEFORE embedding — never held open during slow I/O
  - Embeddings batched in _EMBED_BATCH_SIZE chunks to prevent OOM
  - vectors/chunks length validated before insert
"""

import asyncio
import logging
from functools import partial
from pathlib import Path

import pdfplumber
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from docx import Document as DocxDocument
import markdown
from app.db.models import Document, DocumentStatus, utcnow
from app.db.session import AsyncSessionLocal
from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store
from app.services.document_store import document_store
from app.utils.chunking import chunk_text
from app.utils.text import sanitize_text
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────────
ALLOWED_TYPES: frozenset[str] = frozenset({
    ".pdf",
    ".txt",
    ".html",
    ".md",
    ".docx",
})
_CHUNK_SIZE = 512
_CHUNK_OVERLAP = 100
_EMBED_BATCH_SIZE = 32          # Max chunks per embedding call — prevents OOM
_MAX_TEXT_LEN = 200_000


# ── Parser ─────────────────────────────────────────────────────────────────────






def parse_document(path: Path) -> str:
    """
    Parse supported document formats into plain text.

    Supported:
      - .pdf
      - .txt
      - .html
      - .md
      - .docx
    """

    if not path.exists():
        raise FileNotFoundError(
            f"Document not found: {path}"
        )

    suffix = path.suffix.lower()

    if suffix not in ALLOWED_TYPES:
        raise ValueError(
            f"Unsupported file type '{suffix}'. "
            f"Allowed: {', '.join(sorted(ALLOWED_TYPES))}"
        )

    # PDF
    if suffix == ".pdf":
        with pdfplumber.open(path) as pdf:
            pages = [
                page.extract_text() or ""
                for page in pdf.pages
            ]

        text = "\n".join(pages)

        logger.debug(
            "PDF parsed: path=%s pages=%d chars=%d",
            path.name,
            len(pages),
            len(text),
        )

        return text

    # HTML
    if suffix == ".html":
        html = path.read_text(
            encoding="utf-8",
            errors="ignore",
        )

        text = BeautifulSoup(
            html,
            "html.parser",
        ).get_text(" ")

        logger.debug(
            "HTML parsed: path=%s chars=%d",
            path.name,
            len(text),
        )

        return text

    # Markdown
    if suffix == ".md":

        md_text = path.read_text(
            encoding="utf-8",
            errors="ignore",
        )

        html = markdown.markdown(md_text)

        text = BeautifulSoup(
            html,
            "html.parser",
        ).get_text(" ")

        logger.debug(
            "MD parsed: path=%s chars=%d",
            path.name,
            len(text),
        )

        return text

    # DOCX
    if suffix == ".docx":

        doc = DocxDocument(path)

        paragraphs = [
            p.text.strip()
            for p in doc.paragraphs
            if p.text.strip()
        ]

        text = "\n".join(paragraphs)

        logger.debug(
            "DOCX parsed: path=%s paragraphs=%d chars=%d",
            path.name,
            len(paragraphs),
            len(text),
        )

        return text

    # TXT
    text = path.read_text(
        encoding="utf-8",
        errors="ignore",
    )

    logger.debug(
        "TXT parsed: path=%s chars=%d",
        path.name,
        len(text),
    )

    return text


# ── Batch embedding helper ─────────────────────────────────────────────────────

def _embed_in_batches(chunks: list[str]) -> list[list[float]]:
    """
    Embed chunks in batches to prevent OOM on large documents.
    Synchronous — call via run_in_executor.
    """
    vectors: list[list[float]] = []
    for i in range(0, len(chunks), _EMBED_BATCH_SIZE):
        batch = chunks[i : i + _EMBED_BATCH_SIZE]
        batch_vectors = embed_texts(batch)
        vectors.extend(batch_vectors)
        logger.debug(
            "Embedded batch: %d/%d chunks", min(i + _EMBED_BATCH_SIZE, len(chunks)), len(chunks)
        )
    return vectors


# ── Single document ingestion ──────────────────────────────────────────────────

async def ingest_document(document_id: int, client_id: str) -> int:
    """
    Full ingestion pipeline for one document.

    Pipeline:
      1. Load Document from DB, set status=processing
      2. Parse file → raw text  (executor)
      3. Sanitize + chunk text
      4. Embed chunks in batches (executor)
      5. Validate vector/chunk alignment
      6. Add to vector store
      7. Set status=ready

    Returns:
        Number of chunks indexed. 0 on failure.

    Note:
        DB session is committed and CLOSED before embedding starts.
        Embedding can take 10-60s for large docs — holding an open
        DB connection during that time wastes pool resources.
    """
    # ── 1. Load document ───────────────────────────────────────────────────────
    async with AsyncSessionLocal() as db:
        doc = (
            await db.execute(
                select(Document).where(
                    Document.id == document_id,
                    Document.client_id == client_id,
                    Document.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()

        if doc is None:
            logger.warning(
                "ingest_document: document not found: "
                "document_id=%s client_id=%s",
                document_id, client_id,
            )
            return 0

        doc.status = DocumentStatus.processing
        doc.error_message = None
        await db.commit()
        filename = doc.filename  # capture before session closes

    # ── 2. Parse ───────────────────────────────────────────────────────────────
    # DB session closed above — no connection held during slow I/O
    try:
        path = document_store.safe_path(client_id, filename)
        loop = asyncio.get_running_loop()
        raw_text: str = await loop.run_in_executor(
            None, partial(parse_document, path)
        )
    except Exception as exc:
        logger.error(
            "Document parse failed: document_id=%s client_id=%s error=%s",
            document_id, client_id, exc,
        )
        await _mark_failed(document_id, client_id, str(exc))
        return 0

    # ── 3. Sanitize + chunk ────────────────────────────────────────────────────
    cleaned = sanitize_text(raw_text, max_len=_MAX_TEXT_LEN)
    chunks = chunk_text(cleaned, chunk_size=_CHUNK_SIZE, overlap=_CHUNK_OVERLAP)

    if not chunks:
        logger.warning(
            "No extractable text: document_id=%s client_id=%s",
            document_id, client_id,
        )
        await _mark_failed(document_id, client_id, "No extractable text found.")
        return 0

    logger.info(
        "Document chunked: document_id=%s client_id=%s chunks=%d",
        document_id, client_id, len(chunks),
    )

    # ── 4. Embed ───────────────────────────────────────────────────────────────
    try:
        vectors: list[list[float]] = await loop.run_in_executor(
            None, partial(_embed_in_batches, chunks)
        )
    except Exception as exc:
        logger.error(
            "Document embedding failed: document_id=%s client_id=%s error=%s",
            document_id, client_id, exc,
        )
        await _mark_failed(document_id, client_id, f"Embedding failed: {exc}")
        return 0

    # ── 5. Validate alignment ──────────────────────────────────────────────────
    if len(vectors) != len(chunks):
        msg = (
            f"Vector/chunk count mismatch: vectors={len(vectors)} chunks={len(chunks)}"
        )
        logger.error(
            "Alignment mismatch: document_id=%s client_id=%s %s",
            document_id, client_id, msg,
        )
        await _mark_failed(document_id, client_id, msg)
        return 0

    # ── 6. Index ───────────────────────────────────────────────────────────────
    try:
        await vector_store.add(client_id, vectors, chunks)
    except Exception as exc:
        logger.error(
            "Vector store insert failed: document_id=%s client_id=%s error=%s",
            document_id, client_id, exc,
        )
        await _mark_failed(document_id, client_id, f"Indexing failed: {exc}")
        return 0

    # ── 7. Mark ready ──────────────────────────────────────────────────────────
    async with AsyncSessionLocal() as db:
        doc = (
            await db.execute(
                select(Document).where(Document.id == document_id)
            )
        ).scalar_one_or_none()

        if doc is not None:
            doc.chunk_count = len(chunks)
            doc.status = DocumentStatus.ready
            doc.processed_at = utcnow()
            doc.error_message = None
            await db.commit()

    logger.info(
        "Ingestion complete: document_id=%s client_id=%s chunks=%d",
        document_id, client_id, len(chunks),
    )
    return len(chunks)


# ── Full index rebuild ─────────────────────────────────────────────────────────

async def rebuild_client_index(client_id: str) -> int:
    """
    Rebuild a tenant's entire vector index from all ready, non-deleted documents.

    Called after:
      - Bulk document re-upload
      - Vector store corruption recovery
      - Embedding model change

    Returns:
        Total number of chunks indexed across all documents.
    """
    logger.info("Index rebuild started: client_id=%s", client_id)

    await vector_store.reset_client(client_id)

    # Load all eligible documents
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

    if not docs:
        logger.warning("No ready documents found for rebuild: client_id=%s", client_id)
        return 0

    logger.info(
        "Rebuilding index from %d documents: client_id=%s",
        len(docs), client_id,
    )

    loop = asyncio.get_running_loop()
    total_chunks = 0

    for doc in docs:
        try:
            path = document_store.safe_path(client_id, doc.filename)
            raw_text = await loop.run_in_executor(None, partial(parse_document, path))
            cleaned = sanitize_text(raw_text, max_len=_MAX_TEXT_LEN)
            chunks = chunk_text(cleaned, chunk_size=_CHUNK_SIZE, overlap=_CHUNK_OVERLAP)

            if not chunks:
                logger.warning(
                    "No chunks from document during rebuild: "
                    "document_id=%s client_id=%s",
                    doc.id, client_id,
                )
                continue

            # Embed and index this document's chunks before moving to next
            # Prevents accumulating all vectors in memory across all docs
            vectors = await loop.run_in_executor(
                None, partial(_embed_in_batches, chunks)
            )

            if len(vectors) != len(chunks):
                logger.error(
                    "Alignment mismatch during rebuild — skipping: "
                    "document_id=%s vectors=%d chunks=%d",
                    doc.id, len(vectors), len(chunks),
                )
                continue

            await vector_store.add(client_id, vectors, chunks)
            total_chunks += len(chunks)

            logger.info(
                "Rebuilt document: document_id=%s client_id=%s chunks=%d",
                doc.id, client_id, len(chunks),
            )

        except Exception as exc:
            # Log and continue — one bad document should not abort the rebuild
            logger.exception(
                "Document failed during rebuild — skipping: "
                "document_id=%s client_id=%s error=%s",
                doc.id, client_id, exc,
            )

    logger.info(
        "Index rebuild complete: client_id=%s total_chunks=%d documents=%d",
        client_id, total_chunks, len(docs),
    )
    return total_chunks


# ── Internal helpers ───────────────────────────────────────────────────────────

async def _mark_failed(document_id: int, client_id: str, error: str) -> None:
    """Set document status to failed with error message."""
    try:
        async with AsyncSessionLocal() as db:
            doc = (
                await db.execute(
                    select(Document).where(Document.id == document_id)
                )
            ).scalar_one_or_none()

            if doc is not None:
                doc.status = DocumentStatus.failed
                doc.error_message = error[:500]  # guard against oversized error strings
                await db.commit()
    except Exception as exc:
        logger.error(
            "Failed to mark document as failed: document_id=%s error=%s",
            document_id, exc,
        )