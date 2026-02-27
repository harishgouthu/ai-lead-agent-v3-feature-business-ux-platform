from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import Analytics, RoleEnum, User
from app.db.session import get_db

router = APIRouter()


@router.get('/{client_id}')
async def analytics(
    client_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> list[dict]:
    if user.role != RoleEnum.admin and user.client_id != client_id:
        raise HTTPException(status_code=403, detail='Not authorized for this client')
    rows = (await db.execute(select(Analytics).where(Analytics.client_id == client_id))).scalars().all()
    return [
        {
            'date': str(row.date),
            'total_chats': row.total_chats,
            'leads_captured': row.leads_captured,
            'total_tokens': row.total_tokens,
        }
        for row in rows
    ]
