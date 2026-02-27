from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Lead
from app.db.session import get_db
from app.schemas.lead import LeadOut

router = APIRouter()


@router.get('/{client_id}', response_model=list[LeadOut])
async def list_leads(client_id: str, db: AsyncSession = Depends(get_db)) -> list[LeadOut]:
    rows = (await db.execute(select(Lead).where(Lead.client_id == client_id))).scalars().all()
    return [LeadOut.model_validate(row, from_attributes=True) for row in rows]
