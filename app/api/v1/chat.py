"""Chat API endpoints."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import orchestrate
from app.core.config import get_settings
from app.core.dependencies import get_current_user, validate_client_api_key
from app.core.security import create_chat_token
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ChatResponse, ChatTokenRequest, ChatTokenResponse
from app.utils.text import sanitize_text

router = APIRouter()

_LOCAL_RATE_WINDOW_SECONDS = 60
_local_rate_events: dict[str, deque[float]] = defaultdict(deque)


async def _is_rate_limited(client_id: str) -> bool:
    settings = get_settings()
    limit = max(1, settings.rate_limit_per_minute)
    try:
        redis = Redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)
        key = f"rate_limit:{client_id}"
        current = await redis.incr(key)
        if current == 1:
            await redis.expire(key, _LOCAL_RATE_WINDOW_SECONDS)
        await redis.close()
        return current > limit
    except Exception:
        now = time.monotonic()
        events = _local_rate_events[client_id]
        while events and now - events[0] > _LOCAL_RATE_WINDOW_SECONDS:
            events.popleft()
        events.append(now)
        return len(events) > limit


@router.post("/chat/{client_id}/token", response_model=ChatTokenResponse)
async def create_public_chat_token(
    client_id: str,
    payload: ChatTokenRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ChatTokenResponse:
    """Issue short-lived chat token so browser clients avoid tenant master API key exposure."""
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


@router.post("/chat/{client_id}", response_model=ChatResponse)
async def chat(
    client_id: str,
    payload: ChatRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(validate_client_api_key),
) -> ChatResponse:
    """Handle inbound chat message for a tenant."""
    _ = client

    if await _is_rate_limited(client_id):
        response.headers["Retry-After"] = "60"
        raise HTTPException(status_code=429, detail="Rate limit exceeded")

    clean_message = sanitize_text(payload.message, max_len=1000)
    answer = await orchestrate(db, client_id, payload.session_external_id, payload.channel, clean_message)
    return ChatResponse(response=answer)
