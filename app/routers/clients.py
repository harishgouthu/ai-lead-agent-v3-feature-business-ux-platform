from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.security import hash_api_key
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db
from app.schemas.client import ClientCreate, ClientListResponse, ClientResponse

router = APIRouter()


def _enforce_admin(user: User) -> None:
    if user.role != RoleEnum.admin:
        raise HTTPException(status_code=403, detail="Admin only")


@router.post("", response_model=dict)
async def create_client(
    payload: ClientCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    _enforce_admin(user)

    existing_client = (
        await db.execute(select(Client.id).where(Client.slug == payload.slug))
    ).scalar_one_or_none()
    if existing_client is not None:
        raise HTTPException(status_code=409, detail="Client slug already exists")

    api_key = secrets.token_urlsafe(32)
    client = Client(
        name=payload.name,
        slug=payload.slug,
        system_prompt=payload.system_prompt,
        bot_tone=payload.bot_tone,
        language=payload.language,
        fallback_message=payload.fallback_message,
        lead_capture_mode=payload.lead_capture_mode,
        required_lead_fields=payload.required_lead_fields,
        working_hours=payload.working_hours,
        notification_config=payload.notification_config,
        allowed_origins=payload.allowed_origins,
        api_key_hash=hash_api_key(api_key),
    )
    db.add(client)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Client slug already exists") from None

    await db.refresh(client)
    return {"client": ClientResponse.model_validate(client), "api_key": api_key}


@router.get("", response_model=ClientListResponse)
async def list_clients(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ClientListResponse:
    _enforce_admin(user)

    total = (await db.execute(select(func.count(Client.id)))).scalar_one()
    rows = (
        await db.execute(
            select(Client)
            .order_by(Client.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return ClientListResponse(
        items=[ClientResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )
