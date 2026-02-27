import secrets

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.security import hash_api_key
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db
from app.schemas.client import ClientCreate, ClientOut

router = APIRouter()


@router.post('', response_model=dict)
async def create_client(payload: ClientCreate, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    if user.role != RoleEnum.admin:
        raise HTTPException(status_code=403, detail='Admin only')
    api_key = secrets.token_urlsafe(32)
    client = Client(name=payload.name, slug=payload.slug, fallback_message=payload.fallback_message, api_key_hash=hash_api_key(api_key))
    db.add(client)
    await db.commit()
    await db.refresh(client)
    return {'client': ClientOut.model_validate(client, from_attributes=True), 'api_key': api_key}


@router.get('', response_model=list[ClientOut])
async def list_clients(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> list[ClientOut]:
    if user.role != RoleEnum.admin:
        raise HTTPException(status_code=403, detail='Admin only')
    rows = (await db.execute(select(Client))).scalars().all()
    return [ClientOut.model_validate(row, from_attributes=True) for row in rows]
