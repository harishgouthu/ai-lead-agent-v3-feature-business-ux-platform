from __future__ import annotations

import asyncio

"""
documents.py — Document Management Router

Owner scope: tied to user's tenant.
Admin scope: requires explicit `client_id` query param.
"""

import logging
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.params import Param
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.db.models import Client, Document, DocumentChunk, DocumentStatus, IngestionStatus, RoleEnum, User, utcnow, \
    IngestionJob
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
from app.rag.vector_store import vector_store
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



@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_document(
    file: UploadFile = File(...),
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentUploadResponse:

    _require_owner_or_admin(user)
    scoped_client_id = await _resolve_client_scope(db, user, client_id)

    # ─────────────────────────────────────────────
    # 🔐 Validate filename
    # ─────────────────────────────────────────────
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    filename = file.filename.strip()

    if len(filename) > 255:
        raise HTTPException(status_code=400, detail="Filename too long.")

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type '.{ext}' not allowed."
        )

    # ─────────────────────────────────────────────
    # 🔐 STREAM READ + HASH
    # ─────────────────────────────────────────────
    import hashlib

    hasher = hashlib.sha256()
    content_chunks = []
    total_size = 0

    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break

        total_size += len(chunk)

        if total_size > MAX_FILE_SIZE_BYTES:
            raise HTTPException(status_code=400, detail="File too large.")

        hasher.update(chunk)
        content_chunks.append(chunk)

    if total_size == 0:
        raise HTTPException(status_code=400, detail="File is empty.")

    content = b"".join(content_chunks)
    file_hash = hasher.hexdigest()

    # ─────────────────────────────────────────────
    # 🔴 FAST DEDUP CHECK
    # ─────────────────────────────────────────────
    result = await db.execute(
        select(Document).where(
            Document.client_id == scoped_client_id,
            Document.file_hash == file_hash,
            Document.deleted_at.is_(None),
        )
    )
    existing_doc = result.scalar_one_or_none()

    if existing_doc:
        job = await get_latest_job(existing_doc.id, db)

        return DocumentUploadResponse(
            document_id=existing_doc.id,
            job_id=job.id if job else None,
            status=job.status if job else IngestionStatus.queued,
        )

    # ─────────────────────────────────────────────
    # 🔴 SAFE INSERT + FILE SAVE
    # ─────────────────────────────────────────────
    try:
        doc = Document(
            client_id=scoped_client_id,
            filename=filename,
            file_type=ext,
            status=DocumentStatus.pending,
            version=1,
            file_hash=file_hash,
        )

        db.add(doc)
        await db.flush()

        logger.info(
            "Saving file: client_id=%s filename=%s size=%d",
            scoped_client_id,
            filename,
            len(content),
        )

        # ✅ FILE SAVE (FIXED WITH ROLLBACK)
        try:
            saved_path = await document_store.save(
                scoped_client_id,
                filename,
                content,
            )
        except ValueError as e:
            await db.rollback()  # 🔥 CRITICAL FIX
            logger.exception("DOCUMENT_STORE_VALIDATION_FAILED")
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            await db.rollback()  # 🔥 CRITICAL FIX
            logger.exception("DOCUMENT_STORE_FAILED")
            raise HTTPException(status_code=500, detail="File storage failed")

        doc.filename = saved_path.name

        # ✅ JOB CREATION (FIXED WITH ROLLBACK)
        try:
            job = await create_ingestion_job(
                document_id=doc.id,
                client_id=scoped_client_id,
                db=db,
            )
        except Exception as e:
            await db.rollback()  # 🔥 CRITICAL FIX
            logger.exception("JOB_CREATION_FAILED")
            raise HTTPException(status_code=500, detail="Job creation failed")

        await db.commit()

    # ─────────────────────────────────────────────
    # 🔴 RACE CONDITION HANDLING
    # ─────────────────────────────────────────────
    except IntegrityError:
        await db.rollback()

        result = await db.execute(
            select(Document).where(
                Document.client_id == scoped_client_id,
                Document.file_hash == file_hash,
                Document.deleted_at.is_(None),
            )
        )
        existing_doc = result.scalar_one_or_none()

        if not existing_doc:
            raise HTTPException(
                status_code=500,
                detail="Document conflict occurred but could not be recovered",
            )

        job = await get_latest_job(existing_doc.id, db)

        return DocumentUploadResponse(
            document_id=existing_doc.id,
            job_id=job.id if job else None,
            status=job.status if job else IngestionStatus.queued,
        )

    # ─────────────────────────────────────────────
    # 🔴 HANDLE VALUE ERROR
    # ─────────────────────────────────────────────
    except ValueError as e:
        await db.rollback()
        logger.exception("VALIDATION_ERROR")

        raise HTTPException(
            status_code=400,
            detail=str(e),
        )

    # ─────────────────────────────────────────────
    # 🔴 GENERIC FAILURE
    # ─────────────────────────────────────────────
    except Exception as e:
        logger.exception("upload_transaction_failed")
        await db.rollback()

        raise HTTPException(
            status_code=500,
            detail="Failed to upload document",
        ) from e

    # ─────────────────────────────────────────────
    # ✅ SUCCESS
    # ─────────────────────────────────────────────
    return DocumentUploadResponse(
        document_id=doc.id,
        job_id=job.id,
        status=job.status,
    )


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

    # 🔒 pagination safety
    if limit > 200:
        limit = 200

    try:
        # ─────────────────────────────────────────────
        # 🔎 Base filter
        # ─────────────────────────────────────────────
        base_query = select(Document).where(
            Document.client_id == scoped_client_id,
            Document.deleted_at.is_(None),
        )

        # ─────────────────────────────────────────────
        # 📊 Total count (timeout protected)
        # ─────────────────────────────────────────────
        total_result = await asyncio.wait_for(
            db.execute(
                select(func.count(Document.id)).where(
                    Document.client_id == scoped_client_id,
                    Document.deleted_at.is_(None),
                )
            ),
            timeout=3,
        )

        total = total_result.scalar_one() or 0

        # ─────────────────────────────────────────────
        # 📄 Fetch documents
        # ─────────────────────────────────────────────
        rows_result = await asyncio.wait_for(
            db.execute(
                base_query
                .order_by(Document.uploaded_at.desc())
                .offset(skip)
                .limit(limit)
            ),
            timeout=5,
        )

        rows = rows_result.scalars().all()

        if not rows:
            return DocumentListResponse(items=[], total=0, skip=skip, limit=limit)

        document_ids = [doc.id for doc in rows]

        # ─────────────────────────────────────────────
        # 📦 Fetch latest ingestion jobs
        # ─────────────────────────────────────────────
        jobs_result = await db.execute(
            select(
                IngestionJob.document_id,
                IngestionJob.status,
                IngestionJob.processed_chunks,
                IngestionJob.total_chunks,
                IngestionJob.queued_at,
            )
            .where(IngestionJob.document_id.in_(document_ids))
            .order_by(IngestionJob.document_id, IngestionJob.queued_at.desc())
        )

        job_map = {}
        for j in jobs_result.fetchall():
            if j.document_id not in job_map:
                job_map[j.document_id] = j

        # ─────────────────────────────────────────────
        # 🔴 VERSION-SAFE chunk count (CRITICAL FIX)
        # ─────────────────────────────────────────────
        chunk_rows = await db.execute(
            select(
                DocumentChunk.document_id,
                DocumentChunk.document_version,
                func.count(DocumentChunk.id),
            )
            .where(
                DocumentChunk.document_id.in_(document_ids),
                DocumentChunk.deleted_at.is_(None),
            )
            .group_by(
                DocumentChunk.document_id,
                DocumentChunk.document_version,
            )
        )

        # map: doc_id -> {version: count}
        versioned_counts = {}
        for doc_id, version, count in chunk_rows.all():
            versioned_counts.setdefault(doc_id, {})[version] = count

        # ─────────────────────────────────────────────
        # 🔄 Build response
        # ─────────────────────────────────────────────
        items = []

        for doc in rows:
            job = job_map.get(doc.id)

            ingestion_status = job.status if job else None
            processed_chunks = job.processed_chunks if job else 0
            total_chunks = job.total_chunks if job else 0

            # 🔥 pick only CURRENT version count
            chunk_count = (
                versioned_counts.get(doc.id, {}).get(doc.version, 0)
            )

            items.append(
                DocumentResponse.model_validate(
                    {
                        **doc.__dict__,
                        "chunk_count": int(chunk_count),
                        "ingestion_status": ingestion_status,
                        "processed_chunks": processed_chunks,
                        "total_chunks": total_chunks,
                    }
                )
            )

        return DocumentListResponse(
            items=items,
            total=int(total),
            skip=skip,
            limit=limit,
        )

    except asyncio.TimeoutError:
        logger.error(
            "list_documents_timeout",
            extra={"client_id": scoped_client_id},
        )
        raise HTTPException(
            status_code=504,
            detail="Request timed out while fetching documents",
        )

    except Exception as exc:
        logger.exception(
            "list_documents_failed",
            extra={
                "client_id": scoped_client_id,
                "error": str(exc),
            },
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch documents",
        )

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

    # ─────────────────────────────────────────────
    # 📄 Fetch document
    # ─────────────────────────────────────────────
    doc = await _get_document_or_404(db, document_id)

    _enforce_document_scope(user, doc, scoped_client_id)

    # 🔄 Ensure fresh DB state
    await db.refresh(doc)

    # ─────────────────────────────────────────────
    # 📦 Get latest ingestion job (CRITICAL)
    # ─────────────────────────────────────────────
    job = await get_latest_job(document_id=document_id, db=db)

    ingestion_status = None
    processed_chunks = 0
    total_chunks = 0

    if job and job.client_id == doc.client_id:
        ingestion_status = job.status
        processed_chunks = job.processed_chunks or 0
        total_chunks = job.total_chunks or 0

    # ─────────────────────────────────────────────
    # 📦 Get chunk count (VERSION SAFE)
    # ─────────────────────────────────────────────
    chunk_count = (
        await db.execute(
            select(func.count(DocumentChunk.id)).where(
                DocumentChunk.document_id == doc.id,
                DocumentChunk.client_id == doc.client_id,
                DocumentChunk.deleted_at.is_(None),
                DocumentChunk.document_version == doc.version,  # 🔥 CRITICAL
            )
        )
    ).scalar_one()

    # ─────────────────────────────────────────────
    # 🧠 Build enriched response
    # ─────────────────────────────────────────────
    return DocumentResponse.model_validate(
        {
            **doc.__dict__,
            "chunk_count": int(chunk_count),
            "ingestion_status": ingestion_status,
            "processed_chunks": processed_chunks,
            "total_chunks": total_chunks,
        }
    )



@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_document(
    document_id: int,
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:

    _require_owner_or_admin(user)

    scoped_client_id = (
        await _resolve_client_scope(db, user, client_id)
        if user.role == RoleEnum.admin
        else None
    )

    # ─────────────────────────────────────────────
    # 📄 Fetch + scope check
    # ─────────────────────────────────────────────
    doc = await _get_document_or_404(db, document_id)
    _enforce_document_scope(user, doc, scoped_client_id)

    # 🔴 Idempotent: already deleted
    if doc.deleted_at is not None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    deleted_at = utcnow()

    try:
        # ─────────────────────────────────────────────
        # 🔴 DB transaction (ONLY DB work)
        # ─────────────────────────────────────────────
        doc.deleted_at = deleted_at

        await db.execute(
            update(DocumentChunk)
            .where(
                DocumentChunk.document_id == doc.id,
                DocumentChunk.client_id == doc.client_id,
                DocumentChunk.deleted_at.is_(None),
            )
            .values(deleted_at=deleted_at)
        )

        # ✅ Commit DB first (consistency boundary)
        await db.commit()

    except Exception as exc:
        await db.rollback()

        logger.exception(
            "document_delete_db_failed",
            extra={
                "document_id": document_id,
                "client_id": getattr(doc, "client_id", None),
                "error": str(exc),
            },
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to delete document",
        )

    # ─────────────────────────────────────────────
    # 🔴 Vector cleanup (NON-CRITICAL)
    # ─────────────────────────────────────────────
    try:
        await vector_store.delete_by_filter(
            doc.client_id,
            {"document_id": doc.id},
        )
    except Exception:
        logger.exception(
            "vector_cleanup_failed",
            extra={
                "document_id": doc.id,
                "client_id": doc.client_id,
            },
        )

    # ─────────────────────────────────────────────
    # 🔴 File cleanup (NON-BLOCKING FIX)
    # ─────────────────────────────────────────────
    try:
        await asyncio.to_thread(
            document_store.delete,
            doc.client_id,
            doc.filename,
        )
    except Exception:
        logger.exception(
            "file_delete_failed",
            extra={
                "document_id": doc.id,
                "filename": doc.filename,
            },
        )

    # ─────────────────────────────────────────────
    # ✅ Logging
    # ─────────────────────────────────────────────
    logger.info(
        "document_deleted",
        extra={
            "document_id": doc.id,
            "client_id": doc.client_id,
            "user_id": getattr(user, "id", None),
        },
    )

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

    scoped_client_id = (
        await _resolve_client_scope(db, user, client_id)
        if user.role == RoleEnum.admin
        else None
    )

    # ─────────────────────────────────────────────
    # 📄 Fetch document
    # ─────────────────────────────────────────────
    doc = await _get_document_or_404(db, document_id)
    _enforce_document_scope(user, doc, scoped_client_id)

    # 🔴 Deleted document → safe empty response
    if doc.deleted_at is not None:
        return DocumentChunkListResponse(
            items=[],
            total=0,
            skip=skip,
            limit=limit,
        )

    # 🔴 Pagination safety (extra guard)
    if limit > 200:
        limit = 200

    # ─────────────────────────────────────────────
    # 🔴 Version-safe filter (CRITICAL)
    # ─────────────────────────────────────────────
    base_query = select(DocumentChunk).where(
        DocumentChunk.document_id == document_id,
        DocumentChunk.client_id == doc.client_id,
        DocumentChunk.deleted_at.is_(None),
        DocumentChunk.document_version == doc.version,
    )

    try:
        # ─────────────────────────────────────────────
        # 📊 Total count (timeout protected)
        # ─────────────────────────────────────────────
        total_result = await asyncio.wait_for(
            db.execute(
                select(func.count(DocumentChunk.id)).where(
                    DocumentChunk.document_id == document_id,
                    DocumentChunk.client_id == doc.client_id,
                    DocumentChunk.deleted_at.is_(None),
                    DocumentChunk.document_version == doc.version,
                )
            ),
            timeout=3,
        )

        total = total_result.scalar_one() or 0

        # ─────────────────────────────────────────────
        # 📄 Fetch chunks (ordered + paginated)
        # ─────────────────────────────────────────────
        rows_result = await asyncio.wait_for(
            db.execute(
                base_query
                .order_by(
                    DocumentChunk.chunk_index.asc(),
                    DocumentChunk.id.asc(),
                )
                .offset(skip)
                .limit(limit)
            ),
            timeout=5,
        )

        rows = rows_result.scalars().all()

        # ─────────────────────────────────────────────
        # 🧠 Defensive: ensure no null embedding_id leak
        # ─────────────────────────────────────────────
        safe_rows = [
            row for row in rows
            if row is not None
        ]

        # ─────────────────────────────────────────────
        # ✅ Response
        # ─────────────────────────────────────────────
        return DocumentChunkListResponse(
            items=[
                DocumentChunkResponse.model_validate(row)
                for row in safe_rows
            ],
            total=int(total),
            skip=skip,
            limit=limit,
        )

    except asyncio.TimeoutError:
        logger.error(
            "list_document_chunks_timeout",
            extra={
                "document_id": document_id,
                "client_id": doc.client_id,
            },
        )
        raise HTTPException(
            status_code=504,
            detail="Request timed out while fetching document chunks",
        )

    except Exception as exc:
        logger.exception(
            "list_document_chunks_failed",
            extra={
                "document_id": document_id,
                "client_id": doc.client_id,
                "error": str(exc),
            },
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to fetch document chunks",
        )

@router.get("/{document_id}/ingest/status", response_model=IngestionJobResponse)
async def get_ingestion_status(
    document_id: int,
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> IngestionJobResponse:

    _require_owner_or_admin(user)

    scoped_client_id = (
        await _resolve_client_scope(db, user, client_id)
        if user.role == RoleEnum.admin
        else None
    )

    # ─────────────────────────────────────────────
    # 📄 Fetch document (include deleted)
    # ─────────────────────────────────────────────
    doc = await _get_document_or_404(
        db,
        document_id,
        include_deleted=True,
    )

    _enforce_document_scope(user, doc, scoped_client_id)

    # ─────────────────────────────────────────────
    # 🔴 Fetch latest job (version-aware system)
    # ─────────────────────────────────────────────
    job = await get_latest_job(
        document_id=document_id,
        db=db,
    )

    # ❌ No job or wrong tenant
    if job is None or job.client_id != doc.client_id:
        raise HTTPException(
            status_code=404,
            detail="Ingestion job not found.",
        )

    # ─────────────────────────────────────────────
    # 🔴 Deleted document handling
    # ─────────────────────────────────────────────
    if doc.deleted_at is not None:
        # Allow visibility but mark clearly
        logger.info(
            "ingestion_status_requested_deleted_doc",
            extra={
                "document_id": doc.id,
                "client_id": doc.client_id,
            },
        )

    # ─────────────────────────────────────────────
    # 🔴 Safety: prevent inconsistent state
    # ─────────────────────────────────────────────
    if job.total_chunks < job.processed_chunks:
        logger.warning(
            "ingestion_inconsistent_state",
            extra={
                "job_id": job.id,
                "processed": job.processed_chunks,
                "total": job.total_chunks,
            },
        )

    # ─────────────────────────────────────────────
    # ✅ Return response
    # ─────────────────────────────────────────────
    return IngestionJobResponse.model_validate(job)




@router.post(
    "/{document_id}/ingest/retry",
    response_model=IngestionJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_ingestion(
    document_id: int,
    client_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> IngestionJobResponse:

    _require_owner_or_admin(user)

    scoped_client_id = (
        await _resolve_client_scope(db, user, client_id)
        if user.role == RoleEnum.admin
        else None
    )

    # ─────────────────────────────────────────────
    # 📄 Fetch document
    # ─────────────────────────────────────────────
    doc = await _get_document_or_404(db, document_id)
    _enforce_document_scope(user, doc, scoped_client_id)

    # 🔴 Prevent retry on deleted documents
    if doc.deleted_at is not None:
        raise HTTPException(
            status_code=400,
            detail="Cannot retry ingestion for deleted document.",
        )

    try:
        # ─────────────────────────────────────────────
        # 🔍 Get latest job
        # ─────────────────────────────────────────────
        latest_job = await get_latest_job(
            document_id=document_id,
            db=db,
        )

        # ─────────────────────────────────────────────
        # 🔴 Case 1: No job exists → create new
        # ─────────────────────────────────────────────
        if latest_job is None or latest_job.client_id != doc.client_id:
            new_job = await create_ingestion_job(
                document_id=document_id,
                client_id=doc.client_id,
                db=db,
            )

            await db.commit()

            logger.info(
                "ingestion_retry_new_job_created",
                extra={
                    "document_id": document_id,
                    "client_id": getattr(doc, "client_id", None),
                    "job_id": new_job.id,
                },
            )

            return IngestionJobResponse.model_validate(new_job)

        # ─────────────────────────────────────────────
        # 🔴 Case 2: Active job exists → block retry
        # ─────────────────────────────────────────────
        if latest_job.status in [
            IngestionStatus.queued,
            IngestionStatus.chunking,
            IngestionStatus.embedding,
            IngestionStatus.indexing,
        ]:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "INGESTION_ALREADY_RUNNING",
                    "message": f"Ingestion already in progress (status='{latest_job.status.value if latest_job.status else None}').",
                },
            )

        # ─────────────────────────────────────────────
        # 🔴 Case 3: DONE job → allow reprocessing (IMPORTANT FIX)
        # ─────────────────────────────────────────────
        if latest_job.status == IngestionStatus.done:
            logger.info(
                "ingestion_retry_reprocessing_done",
                extra={
                    "document_id": document_id,
                    "client_id": getattr(doc, "client_id", None),
                    "previous_job": latest_job.id,
                },
            )

        # ─────────────────────────────────────────────
        # 🔴 Case 4: Allow retry ONLY for failed OR done
        # ─────────────────────────────────────────────
        if latest_job.status not in [
            IngestionStatus.failed,
            IngestionStatus.done,
        ]:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "INGESTION_NOT_RETRYABLE",
                    "message": f"Cannot retry — latest job status is '{latest_job.status.value if latest_job.status else None}'.",
                },
            )

        # ─────────────────────────────────────────────
        # 🚀 Create new ingestion job
        # ─────────────────────────────────────────────
        new_job = await create_ingestion_job(
            document_id=document_id,
            client_id=doc.client_id,
            db=db,
        )

        await db.commit()

        logger.info(
            "ingestion_retry_success",
            extra={
                "document_id": document_id,
                "client_id": getattr(doc, "client_id", None),
                "previous_job": latest_job.id,
                "new_job": new_job.id,
            },
        )

        return IngestionJobResponse.model_validate(new_job)

    except HTTPException:
        raise

    except Exception as exc:
        await db.rollback()

        logger.exception(
            "ingestion_retry_failed",
            extra={
                "document_id": document_id,
                "client_id": getattr(doc, "client_id", None),
                "error": str(exc),
            },
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to retry ingestion",
        )