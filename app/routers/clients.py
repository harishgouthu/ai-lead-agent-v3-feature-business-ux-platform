from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.security import hash_api_key
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db
from app.schemas.client import ClientCreate, ClientListResponse, ClientResponse, ClientUpdate

router = APIRouter()


def _enforce_admin(user: User) -> None:
    if user.role != RoleEnum.admin:
        raise HTTPException(status_code=403, detail="Admin only")



def _enforce_admin_or_owner(user: User) -> None:
    if user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(status_code=403, detail="Admin or owner only")


def _enforce_client_scope(user: User, client_id: str) -> None:
    _enforce_admin_or_owner(user)
    if user.role == RoleEnum.owner and user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this client")

def _enforce_client_access(user: User, client: Client) -> None:
    if user.role == RoleEnum.admin:
        return
    if user.role == RoleEnum.owner and user.client_id == client.id:
        return
    raise HTTPException(status_code=403, detail="Not authorized for this client")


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


@router.get("/{client_id}", response_model=ClientResponse)
async def get_client(
    client_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ClientResponse:
    client = (await db.execute(select(Client).where(Client.id == client_id))).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")


    _enforce_client_scope(user, client.id)


    _enforce_client_scope(user, client.id)

    _enforce_client_access(user, client)


    return ClientResponse.model_validate(client)


@router.patch("/{client_id}", response_model=ClientResponse)
async def update_client(
    client_id: str,
    payload: ClientUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ClientResponse:
    client = (await db.execute(select(Client).where(Client.id == client_id))).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")


    _enforce_client_scope(user, client.id)

    updates = payload.model_dump(exclude_unset=True)
    if "slug" in updates and updates["slug"] != client.slug:
        existing_client = (
            await db.execute(select(Client.id).where(Client.slug == updates["slug"], Client.id != client.id))
        ).scalar_one_or_none()
        if existing_client is not None:

<<<<<<< HEAD
          _enforce_client_access(user, client)
=======

    _enforce_client_access(user, client)
>>>>>>> 25faabe09caa0f07617e6696fd7eadc80f5bfc05

    updates = payload.model_dump(exclude_unset=True)
    if "slug" in updates and updates["slug"] != client.slug:
        existing = (
            await db.execute(select(Client.id).where(Client.slug == updates["slug"], Client.id != client_id))
        ).scalar_one_or_none()
        if existing is not None:

            raise HTTPException(status_code=409, detail="Client slug already exists")

    for key, value in updates.items():
        setattr(client, key, value)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Client slug already exists") from None

    await db.refresh(client)
    return ClientResponse.model_validate(client)


@router.delete("/{client_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_client(
    client_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    client = (await db.execute(select(Client).where(Client.id == client_id))).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")

    _enforce_client_scope(user, client.id)


    _enforce_client_access(user, client)

    client.is_active = False
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
