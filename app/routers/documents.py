from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_client, get_current_user
from app.db.models import Client, Document, DocumentChunk, DocumentStatus, IngestionStatus, RoleEnum, User, utcnow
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

router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {"pdf", "txt", "html"}
MAX_FILE_SIZE_MB = 10
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024


@router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> dict[str, str | int]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type '.{ext}' not allowed. Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail=f"File too large. Maximum size is {MAX_FILE_SIZE_MB}MB.")
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="File is empty.")

    try:
        saved_path = await document_store.save(client.id, file.filename, content)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    doc = Document(
        client_id=client.id,
        filename=saved_path.name,
        file_type=ext,
        status=DocumentStatus.pending,
    )
    db.add(doc)
    await db.flush()

    job = await create_ingestion_job(document_id=doc.id, client_id=client.id, db=db)

    await db.commit()
    return {
        "document_id": doc.id,
        "job_id": job.id,
        "status": job.status.value,
    }


@router.get("/", response_model=DocumentListResponse)
async def list_documents(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> DocumentListResponse:
    total = (
        await db.execute(
            select(func.count(Document.id)).where(
                Document.client_id == client.id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(Document)
            .where(
                Document.client_id == client.id,
                Document.deleted_at.is_(None),
            )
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


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> DocumentResponse:
    doc = (
        await db.execute(
            select(Document).where(
                Document.id == document_id,
                Document.client_id == client.id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    return DocumentResponse.model_validate(doc)


@router.get("/{document_id}/chunks", response_model=DocumentChunkListResponse)
async def list_document_chunks(
    document_id: int,
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> DocumentChunkListResponse:
    doc_exists = (
        await db.execute(
            select(Document.id).where(
                Document.id == document_id,
                Document.client_id == client.id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if doc_exists is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    total = (
        await db.execute(
            select(func.count(DocumentChunk.id)).where(
                DocumentChunk.document_id == document_id,
                DocumentChunk.client_id == client.id,
                DocumentChunk.deleted_at.is_(None),
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.document_id == document_id,
                DocumentChunk.client_id == client.id,
                DocumentChunk.deleted_at.is_(None),
            )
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


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> Response:
    doc = (
        await db.execute(
            select(Document).where(
                Document.id == document_id,
                Document.client_id == client.id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    deleted_at = utcnow()
    doc.deleted_at = deleted_at

    await db.execute(
        update(DocumentChunk)
        .where(
            DocumentChunk.document_id == doc.id,
            DocumentChunk.client_id == client.id,
            DocumentChunk.deleted_at.is_(None),
        )
        .values(deleted_at=deleted_at)
    )

    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)




def _enforce_document_scope(user: User, client_id: str) -> None:
    if user.role == RoleEnum.admin:
        return
    if user.role == RoleEnum.owner and user.client_id == client_id:
        return
    raise HTTPException(status_code=403, detail="Not authorized for this document")


@router.get("/{document_id}/chunks", response_model=DocumentChunkListResponse)
async def list_document_chunks(
    document_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DocumentChunkListResponse:
    doc = (await db.execute(select(Document).where(Document.id == document_id))).scalar_one_or_none()
    if doc is None or doc.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Document not found.")

    _enforce_document_scope(user, doc.client_id)

    total = (
        await db.execute(
            select(func.count(DocumentChunk.id)).where(
                DocumentChunk.document_id == document_id,
                DocumentChunk.client_id == doc.client_id,
                DocumentChunk.deleted_at.is_(None),
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.document_id == document_id,
                DocumentChunk.client_id == doc.client_id,
                DocumentChunk.deleted_at.is_(None),
            )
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

@router.get("/{document_id}/ingest/status", response_model=IngestionJobResponse)
async def get_ingestion_status(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> IngestionJobResponse:
    doc_exists = (
        await db.execute(
            select(Document.id).where(
                Document.id == document_id,
                Document.client_id == client.id,
            )
        )
    ).scalar_one_or_none()
    if doc_exists is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    job = await get_latest_job(document_id=document_id, db=db)
    if job is None or job.client_id != client.id:
        raise HTTPException(status_code=404, detail="Ingestion job not found.")

    return IngestionJobResponse.model_validate(job)


@router.post("/{document_id}/ingest/retry", response_model=IngestionJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def retry_ingestion(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(get_current_client),
) -> IngestionJobResponse:
    doc = (
        await db.execute(
            select(Document).where(
                Document.id == document_id,
                Document.client_id == client.id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    latest_job = await get_latest_job(document_id=document_id, db=db)
    if latest_job is None or latest_job.client_id != client.id:
        new_job = await create_ingestion_job(document_id=document_id, client_id=client.id, db=db)
        await db.commit()
        return IngestionJobResponse.model_validate(new_job)

    if latest_job.status != IngestionStatus.failed:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INGESTION_IN_PROGRESS",
                "message": "Latest ingestion job is not failed; retry is not allowed.",
            },
        )

    new_job = await create_ingestion_job(document_id=document_id, client_id=client.id, db=db)
    await db.commit()
    return IngestionJobResponse.model_validate(new_job)
