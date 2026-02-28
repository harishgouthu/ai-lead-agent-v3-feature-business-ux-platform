"""Chat API endpoints."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Response
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import orchestrate
from app.core.config import get_settings
from app.core.dependencies import validate_client_api_key
from app.db.models import Client
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ChatResponse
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
