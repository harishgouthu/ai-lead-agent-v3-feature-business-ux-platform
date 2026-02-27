from typing import Annotated

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token, verify_api_key
from app.db.models import Client, User
from app.db.session import get_db


async def get_current_user(
    db: Annotated[AsyncSession, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(status_code=401, detail='Missing token')
    token = authorization.split(' ', 1)[1]
    payload = decode_token(token)
    user_id = int(payload['sub'])
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail='Invalid user')
    return user


async def validate_client_api_key(
    db: Annotated[AsyncSession, Depends(get_db)],
    client_id: str,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Client:
    client = (await db.execute(select(Client).where(Client.id == client_id))).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail='Client not found')
    if not x_api_key or not verify_api_key(x_api_key, client.api_key_hash):
        raise HTTPException(status_code=401, detail='Invalid API key')
    return client
