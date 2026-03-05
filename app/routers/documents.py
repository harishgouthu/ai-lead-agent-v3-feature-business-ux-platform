from __future__ import annotations

"""
documents.py — Document Management Router

Owner scope: tied to user's tenant.
Admin scope: requires explicit `client_id` query param.
"""

import logging

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.params import Param
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.db.models import Client, Document, DocumentChunk, DocumentStatus, IngestionStatus, RoleEnum, User, utcnow
from app.db.session import get_db
from app.schemas.document import (
    DocumentChunkListResponse,
    DocumentChunkResponse,
    DocumentListResponse,
    DocumentResponse,
    DocumentUploadResponse,
    IngestionJobResponse,
)
from app.services.document_store import document_store
from app.services.ingestion import create_ingestion_job, get_latest_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {"pdf", "txt", "html"}
MAX_FILE_SIZE_MB = 10
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024


def _require_owner_or_admin(user: User) -> None:
    if user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(status_code=403, detail="Owner or admin access required.")


async def _resolve_client_scope(
    db: AsyncSession,
    user: User,
    client_id: str | None,
) -> str:
    """Resolve tenant scope for the request with explicit admin handling."""
    if isinstance(client_id, Param):
        client_id = client_id.default

    if user.role == RoleEnum.owner:
        if not user.client_id:
            raise HTTPException(status_code=400, detail="User has no tenant assigned.")
        if client_id and client_id != user.client_id:
            raise HTTPException(status_code=403, detail="Not authorized for this client.")
        return user.client_id

    if user.role == RoleEnum.admin:
        if not client_id:
            raise HTTPException(status_code=400, detail="Admin must provide client_id.")
        exists = (
            await db.execute(select(Client.id).where(Client.id == client_id, Client.is_active.is_(True)))
        ).scalar_one_or_none()
        if exists is None:
            raise HTTPException(status_code=404, detail="Client not found.")
        return client_id

    raise HTTPException(status_code=403, detail="Owner or admin access required.")


async def _get_document_or_404(
    db: AsyncSession,
    document_id: int,
    *,
    include_deleted: bool = False,
) -> Document:
    conditions = [Document.id == document_id]
    if not include_deleted:
        conditions.append(Document.deleted_at.is_(None))

    doc = (await db.execute(select(Document).where(*conditions))).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return doc


def _enforce_document_scope(user: User, doc: Document, scoped_client_id: str | None) -> None:
    if user.role == RoleEnum.admin:
        if scoped_client_id and doc.client_id != scoped_client_id:
            raise HTTPException(status_code=404, detail="Document not found.")
        return
    if user.role == RoleEnum.owner and user.client_id == doc.client_id:
        return
    raise HTTPException(status_code=403, detail="Not authorized for this document.")


@router.post("/upload", response_model=DocumentUploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentUploadResponse:
    _require_owner_or_admin(user)
    scoped_client_id = await _resolve_client_scope(db, user, client_id)

    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"File type '.{ext}' not allowed. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="File is empty.")
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB.")

    try:
        saved_path = await document_store.save(scoped_client_id, file.filename, content)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    doc = Document(client_id=scoped_client_id, filename=saved_path.name, file_type=ext, status=DocumentStatus.pending)
    db.add(doc)
    await db.flush()

    job = await create_ingestion_job(document_id=doc.id, client_id=scoped_client_id, db=db)
    await db.commit()

    return DocumentUploadResponse(document_id=doc.id, job_id=job.id, status=job.status)


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentListResponse:
    _require_owner_or_admin(user)
    scoped_client_id = await _resolve_client_scope(db, user, client_id)

    base_where = [Document.client_id == scoped_client_id, Document.deleted_at.is_(None)]
    total = (await db.execute(select(func.count(Document.id)).where(*base_where))).scalar_one()
    rows = (
        await db.execute(
            select(Document).where(*base_where).order_by(Document.uploaded_at.desc()).offset(skip).limit(limit)
        )
    ).scalars().all()

    return DocumentListResponse(items=[DocumentResponse.model_validate(row) for row in rows], total=int(total), skip=skip, limit=limit)

@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: int,
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentResponse:
    _require_owner_or_admin(user)

    scoped_client_id = (
        await _resolve_client_scope(db, user, client_id)
        if user.role == RoleEnum.admin
        else None
    )

    doc = await _get_document_or_404(db, document_id)

    _enforce_document_scope(user, doc, scoped_client_id)

    # ⭐ VERY IMPORTANT — force DB sync (fix pending vs ready mismatch)
    await db.refresh(doc)

    return DocumentResponse.model_validate(doc)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_document(
    document_id: int,
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    _require_owner_or_admin(user)
    scoped_client_id = await _resolve_client_scope(db, user, client_id) if user.role == RoleEnum.admin else None

    doc = await _get_document_or_404(db, document_id)
    _enforce_document_scope(user, doc, scoped_client_id)

    deleted_at = utcnow()
    doc.deleted_at = deleted_at
    await db.execute(
        update(DocumentChunk)
        .where(DocumentChunk.document_id == doc.id, DocumentChunk.client_id == doc.client_id, DocumentChunk.deleted_at.is_(None))
        .values(deleted_at=deleted_at)
    )

    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{document_id}/chunks", response_model=DocumentChunkListResponse)
async def list_document_chunks(
    document_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentChunkListResponse:
    _require_owner_or_admin(user)
    scoped_client_id = await _resolve_client_scope(db, user, client_id) if user.role == RoleEnum.admin else None

    doc = await _get_document_or_404(db, document_id)
    _enforce_document_scope(user, doc, scoped_client_id)

    base_where = [DocumentChunk.document_id == document_id, DocumentChunk.client_id == doc.client_id, DocumentChunk.deleted_at.is_(None)]
    total = (await db.execute(select(func.count(DocumentChunk.id)).where(*base_where))).scalar_one()
    rows = (
        await db.execute(
            select(DocumentChunk)
            .where(*base_where)
            .order_by(DocumentChunk.chunk_index.asc(), DocumentChunk.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return DocumentChunkListResponse(items=[DocumentChunkResponse.model_validate(row) for row in rows], total=int(total), skip=skip, limit=limit)


@router.get("/{document_id}/ingest/status", response_model=IngestionJobResponse)
async def get_ingestion_status(
    document_id: int,
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> IngestionJobResponse:
    _require_owner_or_admin(user)
    scoped_client_id = await _resolve_client_scope(db, user, client_id) if user.role == RoleEnum.admin else None

    doc = await _get_document_or_404(db, document_id, include_deleted=True)
    _enforce_document_scope(user, doc, scoped_client_id)

    job = await get_latest_job(document_id=document_id, db=db)
    if job is None or job.client_id != doc.client_id:
        raise HTTPException(status_code=404, detail="Ingestion job not found.")

    return IngestionJobResponse.model_validate(job)


@router.post("/{document_id}/ingest/retry", response_model=IngestionJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def retry_ingestion(
    document_id: int,
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> IngestionJobResponse:
    _require_owner_or_admin(user)
    scoped_client_id = await _resolve_client_scope(db, user, client_id) if user.role == RoleEnum.admin else None

    doc = await _get_document_or_404(db, document_id)
    _enforce_document_scope(user, doc, scoped_client_id)

    latest_job = await get_latest_job(document_id=document_id, db=db)
    if latest_job is None or latest_job.client_id != doc.client_id:
        new_job = await create_ingestion_job(document_id=document_id, client_id=doc.client_id, db=db)
        await db.commit()
        return IngestionJobResponse.model_validate(new_job)

    if latest_job.status != IngestionStatus.failed:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INGESTION_NOT_FAILED",
                "message": f"Cannot retry — latest job status is '{latest_job.status.value}'. Only failed jobs can be retried.",
            },
        )

    new_job = await create_ingestion_job(document_id=document_id, client_id=doc.client_id, db=db)
    await db.commit()
    return IngestionJobResponse.model_validate(new_job)
