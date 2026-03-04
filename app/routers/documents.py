# from __future__ import annotations
#
# from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
# from fastapi.params import Depends as DependsParam, Query as QueryParam
# from sqlalchemy import func, select, update
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.dependencies import get_current_client, get_current_user
# from app.db.models import Client, Document, DocumentChunk, DocumentStatus, IngestionStatus, RoleEnum, User, utcnow
# from app.db.session import get_db
# from app.schemas.document import (
#     DocumentChunkListResponse,
#     DocumentChunkResponse,
#     DocumentListResponse,
#     DocumentResponse,
#     IngestionJobResponse,
# )
# from app.services.document_store import document_store
# from app.services.ingestion import create_ingestion_job, get_latest_job
#
# router = APIRouter(prefix="/documents", tags=["documents"])
#
# ALLOWED_EXTENSIONS = {"pdf", "txt", "html"}
# MAX_FILE_SIZE_MB = 10
# MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
#
#
# @router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
# async def upload_document(
#     file: UploadFile = File(...),
#     db: AsyncSession = Depends(get_db),
#     client: Client = Depends(get_current_client),
# ) -> dict[str, str | int]:
#     if not file.filename:
#         raise HTTPException(status_code=400, detail="Filename is required.")
#
#     ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
#     if ext not in ALLOWED_EXTENSIONS:
#         raise HTTPException(
#             status_code=400,
#             detail=f"File type '.{ext}' not allowed. Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
#         )
#
#     content = await file.read()
#     if len(content) > MAX_FILE_SIZE_BYTES:
#         raise HTTPException(status_code=400, detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB.")
#     if len(content) == 0:
#         raise HTTPException(status_code=400, detail="File is empty.")
#
#     try:
#         saved_path = await document_store.save(client.id, file.filename, content)
#     except ValueError:
#         raise HTTPException(status_code=400, detail="Invalid filename.")
#
#     doc = Document(
#         client_id=client.id,
#         filename=saved_path.name,
#         file_type=ext,
#         status=DocumentStatus.pending,
#     )
#     db.add(doc)
#     await db.flush()
#
#     job = await create_ingestion_job(document_id=doc.id, client_id=client.id, db=db)
#
#     await db.commit()
#     return {
#         "document_id": doc.id,
#         "job_id": job.id,
#         "status": job.status.value,
#     }
#
#
# @router.get("/", response_model=DocumentListResponse)
# async def list_documents(
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     client: Client = Depends(get_current_client),
# ) -> DocumentListResponse:
#     total = (
#         await db.execute(
#             select(func.count(Document.id)).where(
#                 Document.client_id == client.id,
#                 Document.deleted_at.is_(None),
#             )
#         )
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(Document)
#             .where(
#                 Document.client_id == client.id,
#                 Document.deleted_at.is_(None),
#             )
#             .order_by(Document.uploaded_at.desc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return DocumentListResponse(
#         items=[DocumentResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )
#
#
# @router.get("/{document_id}", response_model=DocumentResponse)
# async def get_document(
#     document_id: int,
#     db: AsyncSession = Depends(get_db),
#     client: Client = Depends(get_current_client),
# ) -> DocumentResponse:
#     doc = (
#         await db.execute(
#             select(Document).where(
#                 Document.id == document_id,
#                 Document.client_id == client.id,
#                 Document.deleted_at.is_(None),
#             )
#         )
#     ).scalar_one_or_none()
#
#     if doc is None:
#         raise HTTPException(status_code=404, detail="Document not found.")
#
#     return DocumentResponse.model_validate(doc)
#
#
#
#
#
#
# @router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
# async def delete_document(
#     document_id: int,
#     db: AsyncSession = Depends(get_db),
#     client: Client = Depends(get_current_client),
# ) -> Response:
#     doc = (
#         await db.execute(
#             select(Document).where(
#                 Document.id == document_id,
#                 Document.client_id == client.id,
#                 Document.deleted_at.is_(None),
#             )
#         )
#     ).scalar_one_or_none()
#
#     if doc is None:
#         raise HTTPException(status_code=404, detail="Document not found.")
#
#     deleted_at = utcnow()
#     doc.deleted_at = deleted_at
#
#     await db.execute(
#         update(DocumentChunk)
#         .where(
#             DocumentChunk.document_id == doc.id,
#             DocumentChunk.client_id == client.id,
#             DocumentChunk.deleted_at.is_(None),
#         )
#         .values(deleted_at=deleted_at)
#     )
#
#     await db.commit()
#     return Response(status_code=status.HTTP_204_NO_CONTENT)
#
# def _enforce_document_scope(user: User, client_id: str) -> None:
#     if user.role == RoleEnum.admin:
#         return
#     if user.role == RoleEnum.owner and user.client_id == client_id:
#         return
#     raise HTTPException(status_code=403, detail="Not authorized for this document")
#
#
# @router.get("/{document_id}/chunks", response_model=DocumentChunkListResponse)
# async def list_document_chunks(
#     document_id: int,
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     client: Client | None = Depends(get_current_client),
#     user: User | None = Depends(get_current_user),
# ) -> DocumentChunkListResponse:
#     if isinstance(skip, QueryParam):
#         skip = skip.default
#     if isinstance(limit, QueryParam):
#         limit = limit.default
#     if isinstance(client, DependsParam):
#         client = None
#     if isinstance(user, DependsParam):
#         user = None
#
#     if client is not None:
#         doc_exists = (
#             await db.execute(
#                 select(Document.id).where(
#                     Document.id == document_id,
#                     Document.client_id == client.id,
#                     Document.deleted_at.is_(None),
#                 )
#             )
#         ).scalar_one_or_none()
#         if doc_exists is None:
#             raise HTTPException(status_code=404, detail="Document not found.")
#         client_id = client.id
#     else:
#         doc = (await db.execute(select(Document).where(Document.id == document_id))).scalar_one_or_none()
#         if doc is None or doc.deleted_at is not None:
#             raise HTTPException(status_code=404, detail="Document not found.")
#         if user is not None:
#             _enforce_document_scope(user, doc.client_id)
#         client_id = doc.client_id
#
#     total = (
#         await db.execute(
#             select(func.count(DocumentChunk.id)).where(
#                 DocumentChunk.document_id == document_id,
#                 DocumentChunk.client_id == client_id,
#                 DocumentChunk.deleted_at.is_(None),
#             )
#         )
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(DocumentChunk)
#             .where(
#                 DocumentChunk.document_id == document_id,
#                 DocumentChunk.client_id == client_id,
#                 DocumentChunk.deleted_at.is_(None),
#             )
#             .order_by(DocumentChunk.chunk_index.asc(), DocumentChunk.id.asc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return DocumentChunkListResponse(
#         items=[DocumentChunkResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )
#
# @router.get("/{document_id}/ingest/status", response_model=IngestionJobResponse)
# async def get_ingestion_status(
#     document_id: int,
#     db: AsyncSession = Depends(get_db),
#     client: Client = Depends(get_current_client),
# ) -> IngestionJobResponse:
#     doc_exists = (
#         await db.execute(
#             select(Document.id).where(
#                 Document.id == document_id,
#                 Document.client_id == client.id,
#             )
#         )
#     ).scalar_one_or_none()
#     if doc_exists is None:
#         raise HTTPException(status_code=404, detail="Document not found.")
#
#     job = await get_latest_job(document_id=document_id, db=db)
#     if job is None or job.client_id != client.id:
#         raise HTTPException(status_code=404, detail="Ingestion job not found.")
#
#     return IngestionJobResponse.model_validate(job)
#
#
# @router.post("/{document_id}/ingest/retry", response_model=IngestionJobResponse, status_code=status.HTTP_202_ACCEPTED)
# async def retry_ingestion(
#     document_id: int,
#     db: AsyncSession = Depends(get_db),
#     client: Client = Depends(get_current_client),
# ) -> IngestionJobResponse:
#     doc = (
#         await db.execute(
#             select(Document).where(
#                 Document.id == document_id,
#                 Document.client_id == client.id,
#                 Document.deleted_at.is_(None),
#             )
#         )
#     ).scalar_one_or_none()
#     if doc is None:
#         raise HTTPException(status_code=404, detail="Document not found.")
#
#     latest_job = await get_latest_job(document_id=document_id, db=db)
#     if latest_job is None or latest_job.client_id != client.id:
#         new_job = await create_ingestion_job(document_id=document_id, client_id=client.id, db=db)
#         await db.commit()
#         return IngestionJobResponse.model_validate(new_job)
#
#     if latest_job.status != IngestionStatus.failed:
#         raise HTTPException(
#             status_code=409,
#             detail={
#                 "code": "INGESTION_IN_PROGRESS",
#                 "message": "Latest ingestion job is not failed; retry is not allowed.",
#             },
#         )
#
#     new_job = await create_ingestion_job(document_id=document_id, client_id=client.id, db=db)
#     await db.commit()
#     return IngestionJobResponse.model_validate(new_job)










from __future__ import annotations

"""
documents.py — Document Management Router

All endpoints are owner/admin scoped via JWT (get_current_user).
Documents are the knowledge base for a tenant's RAG chatbot.

Endpoints:
  POST   /documents/upload                    — Upload a document (triggers ingestion)
  GET    /documents                           — List documents for tenant
  GET    /documents/{document_id}             — Get single document
  DELETE /documents/{document_id}             — Soft-delete document + its chunks
  GET    /documents/{document_id}/chunks      — List chunks for a document
  GET    /documents/{document_id}/ingest/status  — Get latest ingestion job status
  POST   /documents/{document_id}/ingest/retry   — Retry a failed ingestion job
"""

import logging

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.db.models import (
    Client,
    Document,
    DocumentChunk,
    DocumentStatus,
    IngestionStatus,
    RoleEnum,
    User,
    utcnow,
)
from app.db.session import get_db
from app.schemas.document import (
    DocumentChunkListResponse,
    DocumentChunkResponse,
    DocumentListResponse,
    DocumentResponse,
    IngestionJobResponse,
)
from app.services.document_store import document_store
from app.services.ingestion import create_ingestion_job, get_latest_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {"pdf", "txt", "html"}
MAX_FILE_SIZE_MB = 10
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024


# ── Auth helpers ───────────────────────────────────────────────────────────────

def _require_owner_or_admin(user: User) -> None:
    """Viewers have read-only access to the dashboard — not to raw document data."""
    if user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(status_code=403, detail="Owner or admin access required.")


def _resolve_client_id(user: User) -> str:
    """
    Resolve the tenant scope for the current user.
    Admin must be scoped at query level — this is for owner-scoped operations.
    """
    if user.role == RoleEnum.admin:
        raise HTTPException(
            status_code=400,
            detail="Admin must specify client_id explicitly. Use the admin-scoped endpoint.",
        )
    if not user.client_id:
        raise HTTPException(status_code=400, detail="User has no tenant assigned.")
    return user.client_id


def _enforce_document_scope(user: User, document_client_id: str) -> None:
    """Ensure the user can access a document belonging to document_client_id."""
    if user.role == RoleEnum.admin:
        return
    if user.role == RoleEnum.owner and user.client_id == document_client_id:
        return
    raise HTTPException(status_code=403, detail="Not authorized for this document.")


async def _get_document_or_404(
    db: AsyncSession,
    document_id: int,
    client_id: str,
    *,
    include_deleted: bool = False,
) -> Document:
    """Fetch a document scoped to a client, raising 404 if not found."""
    conditions = [
        Document.id == document_id,
        Document.client_id == client_id,
    ]
    if not include_deleted:
        conditions.append(Document.deleted_at.is_(None))

    doc = (
        await db.execute(select(Document).where(*conditions))
    ).scalar_one_or_none()

    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return doc


# ── Upload ─────────────────────────────────────────────────────────────────────

@router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, str | int]:
    """
    Upload a document to the tenant knowledge base.
    Triggers an async ingestion job (chunking → embedding → indexing).
    Returns document_id and job_id for status polling.
    """
    _require_owner_or_admin(user)
    client_id = _resolve_client_id(user)

    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type '.{ext}' not allowed. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="File is empty.")
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB.",
        )

    try:
        saved_path = await document_store.save(client_id, file.filename, content)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    doc = Document(
        client_id=client_id,
        filename=saved_path.name,
        file_type=ext,
        status=DocumentStatus.pending,
    )
    db.add(doc)
    await db.flush()  # get doc.id before creating job

    job = await create_ingestion_job(document_id=doc.id, client_id=client_id, db=db)
    await db.commit()

    logger.info("Document uploaded: doc_id=%s job_id=%s client_id=%s", doc.id, job.id, client_id)

    return {
        "document_id": doc.id,
        "job_id": job.id,
        "status": job.status.value,
    }


# ── List documents ─────────────────────────────────────────────────────────────

@router.get("", response_model=DocumentListResponse)
async def list_documents(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentListResponse:
    """List all active (non-deleted) documents for the current user's tenant."""
    _require_owner_or_admin(user)
    client_id = _resolve_client_id(user)

    base_where = [
        Document.client_id == client_id,
        Document.deleted_at.is_(None),
    ]

    total = (
        await db.execute(select(func.count(Document.id)).where(*base_where))
    ).scalar_one()

    rows = (
        await db.execute(
            select(Document)
            .where(*base_where)
            .order_by(Document.uploaded_at.desc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return DocumentListResponse(
        items=[DocumentResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


# ── Get document ───────────────────────────────────────────────────────────────

@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentResponse:
    """Get a single document by ID."""
    _require_owner_or_admin(user)
    client_id = _resolve_client_id(user)

    doc = await _get_document_or_404(db, document_id, client_id)
    return DocumentResponse.model_validate(doc)


# ── Delete document ────────────────────────────────────────────────────────────

@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    """
    Soft-delete a document and all its chunks.
    Sets deleted_at on both Document and DocumentChunk rows.
    Never physically removes data — required for audit and vector store sync.
    """
    _require_owner_or_admin(user)
    client_id = _resolve_client_id(user)

    doc = await _get_document_or_404(db, document_id, client_id)

    deleted_at = utcnow()
    doc.deleted_at = deleted_at

    # Soft-delete all chunks in one bulk update
    await db.execute(
        update(DocumentChunk)
        .where(
            DocumentChunk.document_id == doc.id,
            DocumentChunk.client_id == client_id,
            DocumentChunk.deleted_at.is_(None),
        )
        .values(deleted_at=deleted_at)
    )

    await db.commit()
    logger.info("Document soft-deleted: doc_id=%s client_id=%s", document_id, client_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── List chunks ────────────────────────────────────────────────────────────────

@router.get("/{document_id}/chunks", response_model=DocumentChunkListResponse)
async def list_document_chunks(
    document_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentChunkListResponse:
    """
    List processed chunks for a document.
    Used by owners/admins to inspect RAG knowledge base content.
    """
    _require_owner_or_admin(user)
    client_id = _resolve_client_id(user)

    # Verify document belongs to this tenant
    await _get_document_or_404(db, document_id, client_id)

    base_where = [
        DocumentChunk.document_id == document_id,
        DocumentChunk.client_id == client_id,
        DocumentChunk.deleted_at.is_(None),
    ]

    total = (
        await db.execute(select(func.count(DocumentChunk.id)).where(*base_where))
    ).scalar_one()

    rows = (
        await db.execute(
            select(DocumentChunk)
            .where(*base_where)
            .order_by(DocumentChunk.chunk_index.asc(), DocumentChunk.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return DocumentChunkListResponse(
        items=[DocumentChunkResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


# ── Ingestion status ───────────────────────────────────────────────────────────

@router.get("/{document_id}/ingest/status", response_model=IngestionJobResponse)
async def get_ingestion_status(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> IngestionJobResponse:
    """Get the latest ingestion job status for a document."""
    _require_owner_or_admin(user)
    client_id = _resolve_client_id(user)

    # Verify document ownership (include_deleted=True so status is still visible after delete)
    await _get_document_or_404(db, document_id, client_id, include_deleted=True)

    job = await get_latest_job(document_id=document_id, db=db)
    if job is None or job.client_id != client_id:
        raise HTTPException(status_code=404, detail="Ingestion job not found.")

    return IngestionJobResponse.model_validate(job)


# ── Retry ingestion ────────────────────────────────────────────────────────────

@router.post(
    "/{document_id}/ingest/retry",
    response_model=IngestionJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_ingestion(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> IngestionJobResponse:
    """
    Retry ingestion for a document.
    Only allowed if the latest job has status=failed.
    Creates a fresh job — does not mutate the failed one.
    """
    _require_owner_or_admin(user)
    client_id = _resolve_client_id(user)

    # Document must exist and not be deleted to retry ingestion
    await _get_document_or_404(db, document_id, client_id)

    latest_job = await get_latest_job(document_id=document_id, db=db)

    if latest_job is None or latest_job.client_id != client_id:
        # No job exists yet — create fresh
        new_job = await create_ingestion_job(document_id=document_id, client_id=client_id, db=db)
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

    new_job = await create_ingestion_job(document_id=document_id, client_id=client_id, db=db)
    await db.commit()

    logger.info("Ingestion retry created: doc_id=%s new_job_id=%s client_id=%s", document_id, new_job.id, client_id)
    return IngestionJobResponse.model_validate(new_job)