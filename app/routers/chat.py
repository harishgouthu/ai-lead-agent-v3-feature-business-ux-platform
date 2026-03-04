# from __future__ import annotations
#
# import time
# from collections import defaultdict, deque
#
# from fastapi import APIRouter, Depends, Header, HTTPException, Response
# from redis.asyncio import Redis
# from sqlalchemy import select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.config import get_settings
# from app.core.dependencies import get_current_user, validate_client_api_key
# from app.core.security import create_chat_token, decode_token
# from app.db.models import Client, RoleEnum, User
# from app.db.session import get_db
# from app.schemas.chat import ChatRequest, ChatResponse, ChatTokenRequest, ChatTokenResponse
# from app.services.orchestrator import process_chat_message
#
# router = APIRouter(prefix="/chat", tags=["chat"])
#
# _LOCAL_RATE_WINDOW_SECONDS = 60
# _local_rate_events: dict[str, deque[float]] = defaultdict(deque)
#
#
# async def _is_rate_limited(client_id: str) -> bool:
#     settings = get_settings()
#     limit = max(1, settings.rate_limit_per_minute)
#     try:
#         key = f"rate_limit:{client_id}"
#         async with Redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True) as redis:
#             current = await redis.incr(key)
#             if current == 1:
#                 await redis.expire(key, _LOCAL_RATE_WINDOW_SECONDS)
#         return current > limit
#     except Exception:
#         now = time.monotonic()
#         events = _local_rate_events[client_id]
#         while events and now - events[0] > _LOCAL_RATE_WINDOW_SECONDS:
#             events.popleft()
#         events.append(now)
#         return len(events) > limit
#
#
# @router.post("/{client_id}/token", response_model=ChatTokenResponse)
# async def create_public_chat_token(
#     client_id: str,
#     payload: ChatTokenRequest,
#     current_user: User = Depends(get_current_user),
#     db: AsyncSession = Depends(get_db),
# ) -> ChatTokenResponse:
#     if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
#         raise HTTPException(status_code=403, detail="Owner or admin access required.")
#
#     if current_user.role == RoleEnum.owner and current_user.client_id != client_id:
#         raise HTTPException(status_code=403, detail="Owner can only issue token for own tenant.")
#
#     client = (
#         await db.execute(select(Client).where(Client.id == client_id, Client.is_active.is_(True)))
#     ).scalar_one_or_none()
#     if client is None:
#         raise HTTPException(status_code=404, detail="Client not found.")
#
#     settings = get_settings()
#     return ChatTokenResponse(
#         chat_token=create_chat_token(client_id=client_id, session_external_id=payload.session_external_id),
#         expires_in_seconds=settings.chat_token_expire_minutes * 60,
#     )
#
#
# @router.post("/{client_id}", response_model=ChatResponse)
# async def chat(
#     client_id: str,
#     payload: ChatRequest,
#     response: Response,
#     db: AsyncSession = Depends(get_db),
#     client: Client = Depends(validate_client_api_key),
# ) -> ChatResponse:
#     if client.id != client_id:
#         raise HTTPException(status_code=403, detail="Client mismatch in credentials.")
#
#     if await _is_rate_limited(client_id):
#         response.headers["Retry-After"] = "60"
#         raise HTTPException(status_code=429, detail="Rate limit exceeded")
#
#     result = await process_chat_message(
#         db,
#         client=client,
#         client_id=client_id,
#         message=payload.message,
#         session_external_id=payload.session_external_id,
#         channel=payload.channel,
#     )
#     await db.commit()
#     return result






from __future__ import annotations

"""
chat.py — Chat Router

Endpoints:
  POST /{client_id}/token  — Owner/admin issues a short-lived chat token for frontend
  POST /{client_id}        — Visitor sends a message (authenticated via API key)

Rate limiting:
  Primary  — Redis sliding window (shared across workers)
  Fallback — In-process deque (single worker only, used when Redis is unavailable)
"""

import logging
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from redis.asyncio import Redis, ConnectionPool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.dependencies import get_current_user, validate_client_api_key
from app.core.security import create_chat_token, decode_token
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ChatResponse, ChatTokenRequest, ChatTokenResponse
from app.services.orchestrator import process_chat_message

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

_RATE_WINDOW_SECONDS = 60

# ── Redis connection pool ─────────────────────────────────────────────────────
# One pool shared across all requests — not recreated per call.
# Initialised lazily on first use so settings are fully loaded.

_redis_pool: ConnectionPool | None = None


def _get_redis_pool() -> ConnectionPool:
    global _redis_pool
    if _redis_pool is None:
        settings = get_settings()
        _redis_pool = ConnectionPool.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            max_connections=20,
        )
    return _redis_pool


# ── In-process fallback rate limiter ─────────────────────────────────────────
# Used only when Redis is unavailable.
# Bounded by _FALLBACK_MAX_CLIENTS to prevent unbounded memory growth.

_FALLBACK_MAX_CLIENTS = 500
_local_rate_events: dict[str, deque[float]] = defaultdict(deque)


def _local_is_rate_limited(client_id: str, limit: int) -> bool:
    """
    Sliding window rate check using an in-process deque.
    Evicts the oldest client_id entry when the cache exceeds _FALLBACK_MAX_CLIENTS
    to prevent unbounded memory growth in long-running processes.
    """
    now = time.monotonic()
    events = _local_rate_events[client_id]

    # Evict expired events for this client
    while events and now - events[0] > _RATE_WINDOW_SECONDS:
        events.popleft()

    # Evict oldest client if cache is too large
    if len(_local_rate_events) > _FALLBACK_MAX_CLIENTS:
        oldest_key = next(iter(_local_rate_events))
        del _local_rate_events[oldest_key]
        logger.warning("Local rate limiter evicted client_id=%s (cache full)", oldest_key)

    events.append(now)
    return len(events) > limit


# ── Rate limit check ──────────────────────────────────────────────────────────

async def _is_rate_limited(client_id: str) -> bool:
    """
    Check rate limit using Redis sliding window.
    Falls back to in-process limiter if Redis is unavailable.
    """
    settings = get_settings()
    limit = max(1, settings.rate_limit_per_minute)
    key = f"rate_limit:{client_id}"

    try:
        redis = Redis(connection_pool=_get_redis_pool())
        current = await redis.incr(key)
        if current == 1:
            await redis.expire(key, _RATE_WINDOW_SECONDS)
        return current > limit

    except Exception as exc:
        logger.warning(
            "Redis unavailable for rate limiting (client_id=%s), using local fallback: %s",
            client_id,
            exc,
        )
        return _local_is_rate_limited(client_id, limit)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/{client_id}/token", response_model=ChatTokenResponse)
async def create_public_chat_token(
    client_id: str,
    payload: ChatTokenRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatTokenResponse:
    """
    Issue a short-lived chat token for the frontend widget.
    The token allows the visitor to chat without exposing the tenant API key.

    - Admin can issue tokens for any tenant
    - Owner can only issue tokens for their own tenant
    """
    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(status_code=403, detail="Owner or admin access required.")

    if current_user.role == RoleEnum.owner and current_user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Owner can only issue tokens for their own tenant.")

    client = (
        await db.execute(
            select(Client).where(Client.id == client_id, Client.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")

    settings = get_settings()
    return ChatTokenResponse(
        chat_token=create_chat_token(
            client_id=client_id,
            session_external_id=payload.session_external_id,
        ),
        expires_in_seconds=settings.chat_token_expire_minutes * 60,
    )


@router.post("/{client_id}", response_model=ChatResponse)
async def chat(
    client_id: str,
    payload: ChatRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(validate_client_api_key),
    x_chat_token: str | None = Header(default=None),
) -> ChatResponse:
    """
    Process a visitor chat message.

    Authentication: tenant API key via validate_client_api_key dependency.
    The client_id in the path must match the API key's tenant — prevents
    one tenant's key being used against another tenant's endpoint.
    """
    if client.id != client_id:
        raise HTTPException(status_code=403, detail="API key does not match the requested tenant.")

    if not client.is_active:
        raise HTTPException(status_code=403, detail="Tenant is inactive.")

    if x_chat_token:
        try:
            chat_payload = decode_token(x_chat_token)
        except ValueError:
            raise HTTPException(status_code=401, detail="Invalid or expired chat token.")

        token_session = chat_payload.get("sid")
        if token_session and token_session != payload.session_external_id:
            raise HTTPException(status_code=403, detail="Chat token does not match the session.")

    if await _is_rate_limited(client_id):
        response.headers["Retry-After"] = str(_RATE_WINDOW_SECONDS)
        raise HTTPException(status_code=429, detail="Rate limit exceeded. Please slow down.")

    result = await process_chat_message(
        db,
        client=client,
        client_id=client_id,
        message=payload.message,
        session_external_id=payload.session_external_id,
        channel=payload.channel,
    )

    await db.commit()
    return result