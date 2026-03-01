from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.dependencies import get_current_user, validate_client_api_key
from app.core.security import create_chat_token
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ChatResponse, ChatTokenRequest, ChatTokenResponse
from app.services.chat_orchestrator import process_chat_message

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/{client_id}/token", response_model=ChatTokenResponse)
async def create_public_chat_token(
    client_id: str,
    payload: ChatTokenRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatTokenResponse:
    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(status_code=403, detail="Owner or admin access required.")

    if current_user.role == RoleEnum.owner and current_user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Owner can only issue token for own tenant.")

    client = (
        await db.execute(select(Client).where(Client.id == client_id, Client.is_active.is_(True)))
    ).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")

    settings = get_settings()
    return ChatTokenResponse(
        chat_token=create_chat_token(client_id=client_id, session_external_id=payload.session_external_id),
        expires_in_seconds=settings.chat_token_expire_minutes * 60,
    )


@router.post("/{client_id}", response_model=ChatResponse)
async def chat(
    client_id: str,
    payload: ChatRequest,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(validate_client_api_key),
) -> ChatResponse:
    # 1. Authenticate via X-Chat-Token or X-API-Key (handled by dependency)
    if client.id != client_id:
        raise HTTPException(status_code=403, detail="Client mismatch in credentials.")

    return await process_chat_message(
        db,
        client=client,
        client_id=client_id,
        message=payload.message,
        session_external_id=payload.session_external_id,
        channel=payload.channel,
    )
