from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Analytics
from app.db.session import get_db

router = APIRouter()


@router.get('/{client_id}')
async def analytics(client_id: str, db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = (await db.execute(select(Analytics).where(Analytics.client_id == client_id))).scalars().all()
    return [{'date': str(row.date), 'total_chats': row.total_chats, 'leads_captured': row.leads_captured, 'total_tokens': row.total_tokens} for row in rows]
