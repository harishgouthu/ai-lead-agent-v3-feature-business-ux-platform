# from __future__ import annotations
#
# from typing import Annotated
#
# import structlog
# from fastapi import Depends, Header, HTTPException, status
# from sqlalchemy import select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.security import decode_token, verify_api_key
# from app.db.models import Client, RoleEnum, User
# from app.db.session import get_db
#
# logger = structlog.get_logger(__name__)
#
#
# async def get_current_user(
#     db: Annotated[AsyncSession, Depends(get_db)],
#     authorization: Annotated[str | None, Header()] = None,
# ) -> User:
#     """Validate JWT Bearer token and return current user."""
#     if not authorization or not authorization.startswith("Bearer "):
#         raise HTTPException(
#             status_code=status.HTTP_401_UNAUTHORIZED,
#             detail="Missing or invalid authorization header.",
#             headers={"WWW-Authenticate": "Bearer"},
#         )
#
#     token = authorization.split(" ", 1)[1]
#
#     try:
#         payload = decode_token(token)
#     except ValueError:
#         raise HTTPException(
#             status_code=status.HTTP_401_UNAUTHORIZED,
#             detail="Invalid or expired token.",
#             headers={"WWW-Authenticate": "Bearer"},
#         )
#
#     if payload.get("type") != "access":
#         raise HTTPException(
#             status_code=status.HTTP_401_UNAUTHORIZED,
#             detail="Invalid token type.",
#         )
#
#     user_id = payload.get("sub")
#     if not user_id:
#         raise HTTPException(
#             status_code=status.HTTP_401_UNAUTHORIZED,
#             detail="Invalid token payload.",
#         )
#
#     user = (
#         await db.execute(select(User).where(User.id == int(user_id)))
#     ).scalar_one_or_none()
#
#     if user is None:
#         raise HTTPException(
#             status_code=status.HTTP_401_UNAUTHORIZED,
#             detail="User not found.",
#         )
#
#     if not user.is_active:
#         raise HTTPException(
#             status_code=status.HTTP_403_FORBIDDEN,
#             detail="Account is deactivated.",
#         )
#
#     return user
#
#
# async def require_admin(
#     current_user: Annotated[User, Depends(get_current_user)],
# ) -> User:
#     """Only allow admin role."""
#     if current_user.role != RoleEnum.admin:
#         raise HTTPException(
#             status_code=status.HTTP_403_FORBIDDEN,
#             detail="Admin access required.",
#         )
#     return current_user
#
#
# async def require_owner_or_admin(
#     current_user: Annotated[User, Depends(get_current_user)],
# ) -> User:
#     """Allow admin or owner roles."""
#     if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
#         raise HTTPException(
#             status_code=status.HTTP_403_FORBIDDEN,
#             detail="Owner or admin access required.",
#         )
#     return current_user
#
#
# async def validate_client_api_key(
#     db: Annotated[AsyncSession, Depends(get_db)],
#     client_id: str | None = None,
#     x_api_key: Annotated[str | None, Header()] = None,
#     x_chat_token: Annotated[str | None, Header()] = None,
# ) -> Client:
#     """Validate X-API-Key or short-lived X-Chat-Token and return client."""
#     if not x_api_key and not x_chat_token:
#         raise HTTPException(
#             status_code=status.HTTP_401_UNAUTHORIZED,
#             detail="Missing X-API-Key or X-Chat-Token header.",
#         )
#
#     if client_id is not None:
#         client = (
#             await db.execute(
#                 select(Client).where(
#                     Client.id == client_id,
#                     Client.is_active.is_(True),
#                 )
#             )
#         ).scalar_one_or_none()
#         if client is None:
#             raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client not found.")
#
#         if x_api_key and verify_api_key(x_api_key, client.api_key_hash):
#             return client
#
#         if x_chat_token:
#             try:
#                 payload = decode_token(x_chat_token)
#             except ValueError:
#                 raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid chat token.")
#
#             if payload.get("type") == "chat" and payload.get("sub") == str(client_id):
#                 return client
#
#         logger.warning("invalid_api_key_attempt", client_id=client_id)
#         raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key or chat token.")
#
#     raise HTTPException(
#         status_code=status.HTTP_400_BAD_REQUEST,
#         detail="client_id path parameter is required for API key or chat token authentication.",
#     )
#
#
# async def get_current_client(
#     db: Annotated[AsyncSession, Depends(get_db)],
#     client_id: str | None = None,
#     x_api_key: Annotated[str | None, Header()] = None,
#     x_chat_token: Annotated[str | None, Header()] = None,
# ) -> Client:
#     """Alias of validate_client_api_key with new name."""
#     return await validate_client_api_key(
#         db=db,
#         client_id=client_id,
#         x_api_key=x_api_key,
#         x_chat_token=x_chat_token,
#     )
#
#
# CurrentUser = Annotated[User, Depends(get_current_user)]
# CurrentClient = Annotated[Client, Depends(get_current_client)]
# AdminUser = Annotated[User, Depends(require_admin)]
# OwnerOrAdmin = Annotated[User, Depends(require_owner_or_admin)]


from __future__ import annotations

"""
core/dependencies.py — FastAPI Auth Dependencies

Provides injectable dependencies for all route handlers.

Auth strategies:
  JWT Bearer token  → get_current_user()        (dashboard / management APIs)
  X-API-Key header  → validate_client_api_key() (chat widget, direct API access)
  X-Chat-Token      → validate_client_api_key() (short-lived public widget token)

Role guards (composable via Depends):
  require_admin()          → admin only
  require_owner_or_admin() → owner or admin

Type aliases (use in route signatures for brevity):
  CurrentUser   = Annotated[User, Depends(get_current_user)]
  AdminUser     = Annotated[User, Depends(require_admin)]
  OwnerOrAdmin  = Annotated[User, Depends(require_owner_or_admin)]
  CurrentClient = Annotated[Client, Depends(validate_client_api_key)]
"""

import logging
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token, verify_api_key
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db

logger = logging.getLogger(__name__)

_BEARER_PREFIX = "Bearer "


# ── JWT auth ───────────────────────────────────────────────────────────────────

async def get_current_user(
    db: Annotated[AsyncSession, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """
    Validate JWT Bearer token and return the authenticated user.

    Checks:
      - Authorization header present and prefixed with "Bearer "
      - Token decodes without error
      - Token type is "access" (not "refresh" or "invite")
      - User exists in DB
      - User account is active

    All failures return 401 with the same detail to prevent user enumeration.
    Active account check returns 403 (authenticated but forbidden).
    """
    if not authorization or not authorization.startswith(_BEARER_PREFIX):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization header.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization[len(_BEARER_PREFIX):]

    try:
        payload = decode_token(token)
    except ValueError as exc:
        logger.warning("JWT decode failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if payload.get("type") != "access":
        logger.warning(
            "Wrong token type used for user auth: type=%s",
            payload.get("type"),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    if not user_id:
        logger.warning("JWT has no 'sub' claim.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # User.id is integer in this project; reject non-integer sub early.
    try:
        parsed_user_id = int(user_id)
    except (ValueError, TypeError):
        logger.warning("JWT sub is not a valid integer user id: sub=%s", user_id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = (
        await db.execute(
            select(User).where(User.id == parsed_user_id)
        )
    ).scalar_one_or_none()

    if user is None:
        logger.warning("JWT references non-existent user: sub=%s", user_id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        logger.warning(
            "Deactivated user attempted login: user_id=%s email=%s",
            user.id, user.email,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )

    return user


# ── Role guards ────────────────────────────────────────────────────────────────

async def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Restrict endpoint to admin role only."""
    if current_user.role != RoleEnum.admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required.",
        )
    return current_user


async def require_owner_or_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Restrict endpoint to owner or admin roles."""
    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Owner or admin access required.",
        )
    return current_user


# ── API key / chat token auth ──────────────────────────────────────────────────

async def validate_client_api_key(
    client_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_api_key: Annotated[str | None, Header()] = None,
    x_chat_token: Annotated[str | None, Header()] = None,
) -> Client:
    """
    Validate X-API-Key or X-Chat-Token and return the authenticated Client.

    Called as a dependency on public-facing chat endpoints.
    `client_id` is received from the path parameter of the route:
        POST /chat/{client_id}

    FastAPI injects path params into dependencies automatically when the
    dependency is used on a route that declares the same param name.

    Auth priority:
      1. X-API-Key  — permanent tenant API key (hashed in DB)
      2. X-Chat-Token — short-lived JWT issued by /chat/{client_id}/token

    Both are rejected if client is inactive.
    """
    if not x_api_key and not x_chat_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key or X-Chat-Token header.",
        )

    client = (
        await db.execute(
            select(Client).where(
                Client.id == client_id,
                Client.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()

    if client is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Client not found.",
        )

    # ── Try API key first ──────────────────────────────────────────────────────
    if x_api_key:
        normalized_api_key = x_api_key.strip()
        if verify_api_key(normalized_api_key, client.api_key_hash):
            return client
        logger.warning(
            "Invalid API key attempt: client_id=%s provided_length=%s",
            client_id,
            len(normalized_api_key),
        )

    # ── Try chat token ─────────────────────────────────────────────────────────
    if x_chat_token:
        try:
            payload = decode_token(x_chat_token)
        except ValueError as exc:
            logger.warning(
                "Invalid chat token: client_id=%s error=%s",
                client_id, exc,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired chat token.",
            )

        if payload.get("type") != "chat":
            logger.warning(
                "Wrong token type used as chat token: type=%s client_id=%s",
                payload.get("type"), client_id,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type.",
            )

        # Chat token stores client_id in both "sub" and "client_id" claims
        # depending on create_chat_token() implementation — check both
        token_client_id = payload.get("client_id") or payload.get("sub")
        if token_client_id == str(client_id):
            return client

        logger.warning(
            "Chat token client_id mismatch: expected=%s got=%s",
            client_id, token_client_id,
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid API key or chat token.",
    )


# ── Type aliases ───────────────────────────────────────────────────────────────
# Use these in route signatures for brevity and type safety.
#
# Example:
#   async def my_route(user: CurrentUser) -> ...:
#   async def admin_route(user: AdminUser) -> ...:
#   async def chat_route(client: CurrentClient) -> ...:

CurrentUser   = Annotated[User,   Depends(get_current_user)]
AdminUser     = Annotated[User,   Depends(require_admin)]
OwnerOrAdmin  = Annotated[User,   Depends(require_owner_or_admin)]
CurrentClient = Annotated[Client, Depends(validate_client_api_key)]