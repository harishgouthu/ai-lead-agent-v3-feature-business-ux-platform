from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token, verify_api_key
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db

logger = structlog.get_logger(__name__)


async def get_current_user(
    db: Annotated[AsyncSession, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """Validate JWT Bearer token and return current user."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization header.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization.split(" ", 1)[1]

    try:
        payload = decode_token(token)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
        )

    user = (
        await db.execute(select(User).where(User.id == int(user_id)))
    ).scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )

    return user


async def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Only allow admin role."""
    if current_user.role != RoleEnum.admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required.",
        )
    return current_user


async def require_owner_or_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Allow admin or owner roles."""
    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Owner or admin access required.",
        )
    return current_user


async def validate_client_api_key(
    db: Annotated[AsyncSession, Depends(get_db)],
    client_id: str | None = None,
    x_api_key: Annotated[str | None, Header()] = None,
    x_chat_token: Annotated[str | None, Header()] = None,
) -> Client:
    """Validate X-API-Key or short-lived X-Chat-Token and return client."""
    if not x_api_key and not x_chat_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key or X-Chat-Token header.",
        )

    if client_id is not None:
        client = (
            await db.execute(
                select(Client).where(
                    Client.id == client_id,
                    Client.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if client is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client not found.")

        if x_api_key and verify_api_key(x_api_key, client.api_key_hash):
            return client

        if x_chat_token:
            try:
                payload = decode_token(x_chat_token)
            except ValueError:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid chat token.")

            if payload.get("type") == "chat" and payload.get("sub") == str(client_id):
                return client

        logger.warning("invalid_api_key_attempt", client_id=client_id)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key or chat token.")

    if x_chat_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="client_id path param is required when using X-Chat-Token.",
        )

    clients = (await db.execute(select(Client).where(Client.is_active.is_(True)))).scalars().all()
    for client in clients:
        if x_api_key and verify_api_key(x_api_key, client.api_key_hash):
            return client

    logger.warning("invalid_api_key_attempt", client_id="unknown")
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key.")


async def get_current_client(
    db: Annotated[AsyncSession, Depends(get_db)],
    client_id: str | None = None,
    x_api_key: Annotated[str | None, Header()] = None,
    x_chat_token: Annotated[str | None, Header()] = None,
) -> Client:
    """Alias of validate_client_api_key with new name."""
    return await validate_client_api_key(
        db=db,
        client_id=client_id,
        x_api_key=x_api_key,
        x_chat_token=x_chat_token,
    )


CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentClient = Annotated[Client, Depends(get_current_client)]
AdminUser = Annotated[User, Depends(require_admin)]
OwnerOrAdmin = Annotated[User, Depends(require_owner_or_admin)]
