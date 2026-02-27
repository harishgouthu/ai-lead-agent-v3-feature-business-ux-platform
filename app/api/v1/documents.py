from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document
from app.db.session import get_db
from app.schemas.document import DocumentOut
from app.services.document_store import document_store

router = APIRouter()


@router.post('/{client_id}', response_model=DocumentOut)
async def upload_document(client_id: str, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)) -> DocumentOut:
    content = await file.read()
    await document_store.save(client_id, file.filename, content)
    doc = Document(client_id=client_id, filename=file.filename, file_type=file.filename.split('.')[-1], status='pending')
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    return DocumentOut.model_validate(doc, from_attributes=True)


@router.get('/{client_id}', response_model=list[DocumentOut])
async def list_documents(client_id: str, db: AsyncSession = Depends(get_db)) -> list[DocumentOut]:
    rows = (await db.execute(select(Document).where(Document.client_id == client_id))).scalars().all()
    return [DocumentOut.model_validate(row, from_attributes=True) for row in rows]
