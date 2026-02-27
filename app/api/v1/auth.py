from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, create_refresh_token, decode_token, hash_password, verify_password
from app.db.models import User
from app.db.session import get_db
from app.schemas.user import TokenPair, UserCreate, UserLogin

router = APIRouter()


@router.post('/register', response_model=TokenPair)
async def register(payload: UserCreate, db: AsyncSession = Depends(get_db)) -> TokenPair:
    existing = (await db.execute(select(User).where(User.email == payload.email))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail='Email exists')
    user = User(email=payload.email, hashed_password=hash_password(payload.password), role=payload.role, client_id=payload.client_id)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return TokenPair(access_token=create_access_token(str(user.id)), refresh_token=create_refresh_token(str(user.id)))


@router.post('/login', response_model=TokenPair)
async def login(payload: UserLogin, db: AsyncSession = Depends(get_db)) -> TokenPair:
    user = (await db.execute(select(User).where(User.email == payload.email))).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail='Invalid credentials')
    return TokenPair(access_token=create_access_token(str(user.id)), refresh_token=create_refresh_token(str(user.id)))


@router.post('/refresh', response_model=TokenPair)
async def refresh(refresh_token: str) -> TokenPair:
    payload = decode_token(refresh_token)
    if payload.get('type') != 'refresh':
        raise HTTPException(status_code=401, detail='Invalid token type')
    sub = payload['sub']
    return TokenPair(access_token=create_access_token(sub), refresh_token=create_refresh_token(sub))
