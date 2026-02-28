from __future__ import annotations

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_client
from app.db.models import Client, Document, DocumentStatus
from app.db.session import get_db
from app.db.models import utcnow
from app.rag.ingestion import ingest_document
from app.schemas.document import DocumentOut
from app.services.document_store import document_store

logger = structlog.get_logger(__name__)

router = APIRouter()

# ── allowed file types ────────────────────────────────────────────────────────
ALLOWED_EXTENSIONS = {"pdf", "txt", "html"}
MAX_FILE_SIZE_MB = 10
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024


# ── upload document ───────────────────────────────────────────────────────────
@router.post("/upload", response_model=DocumentOut)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> DocumentOut:
    """
    Upload a document for the authenticated client.
    Triggers background ingestion job after upload.
    """
    # ── validate file extension ───────────────────────────────────────────────
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    ext = file.filename.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type '.{ext}' not allowed. Allowed types: {', '.join(ALLOWED_EXTENSIONS)}",
        )

    # ── read and validate file size ───────────────────────────────────────────
    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB.",
        )
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="File is empty.")

    # ── save file to disk ─────────────────────────────────────────────────────
    try:
        saved_path = await document_store.save(client.id, file.filename, content)
    except Exception as e:
        if isinstance(e, ValueError):
            raise HTTPException(status_code=400, detail="Invalid filename.")
        logger.error("document_save_failed", client_id=client.id, filename=file.filename, error=str(e))
        raise HTTPException(status_code=500, detail="Failed to save document.")

    # ── create document record in DB ──────────────────────────────────────────
    doc = Document(
        client_id=client.id,
        filename=saved_path.name,
        file_type=ext,
        status=DocumentStatus.pending,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    logger.info("document_uploaded", client_id=client.id, document_id=doc.id, filename=file.filename)

    # ── trigger background ingestion ──────────────────────────────────────────
    background_tasks.add_task(ingest_document, doc.id, client.id)

    return DocumentOut.model_validate(doc, from_attributes=True)


# ── list documents ────────────────────────────────────────────────────────────
@router.get("/", response_model=list[DocumentOut])
async def list_documents(
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> list[DocumentOut]:
    """List all active documents for the authenticated client."""
    result = await db.execute(
        select(Document)
        .where(
            Document.client_id == client.id,
            Document.deleted_at.is_(None),   # exclude soft deleted
        )
        .order_by(Document.uploaded_at.desc())
    )
    rows = result.scalars().all()
    return [DocumentOut.model_validate(row, from_attributes=True) for row in rows]


# ── get single document ───────────────────────────────────────────────────────
@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> DocumentOut:
    """Get a single document by ID for the authenticated client."""
    result = await db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.client_id == client.id,   # tenant isolation
            Document.deleted_at.is_(None),
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return DocumentOut.model_validate(doc, from_attributes=True)


# ── soft delete document ──────────────────────────────────────────────────────
@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_document(
    document_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
 ) -> Response:
    """
    Soft delete a document.
    Triggers vector index rebuild after deletion.
    """
    result = await db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.client_id == client.id,   # tenant isolation
            Document.deleted_at.is_(None),
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    # soft delete — set deleted_at timestamp
    doc.deleted_at = utcnow()
    doc.status = DocumentStatus.failed
    await db.commit()

    logger.info("document_deleted", client_id=client.id, document_id=doc.id, filename=doc.filename)

    # rebuild vector index without this document
    from app.rag.ingestion import rebuild_client_index
    background_tasks.add_task(rebuild_client_index, client.id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
