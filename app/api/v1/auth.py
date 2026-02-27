from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db.models import RoleEnum, User
from app.db.session import get_db
from app.schemas.user import RefreshRequest, TokenPair, UserCreate, UserLogin, UserOut

logger = structlog.get_logger(__name__)

router = APIRouter()


# ── register ──────────────────────────────────────────────────────────────────
@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TokenPair:
    """
    Register a new user.
    Only admins can create new users.
    Owners can only create viewer accounts for their own client.
    """
    # ── only admins and owners can register users ─────────────────────────────
    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to create users.",
        )

    # ── owners can only create viewers for their own client ───────────────────
    if current_user.role == RoleEnum.owner:
        if payload.role != RoleEnum.viewer:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Owners can only create viewer accounts.",
            )
        if payload.client_id != current_user.client_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot create users for other clients.",
            )

    # ── prevent duplicate email ───────────────────────────────────────────────
    existing = (
        await db.execute(select(User).where(User.email == payload.email))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to create account with provided details.",
        )

    # ── create user ───────────────────────────────────────────────────────────
    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        role=payload.role,
        client_id=payload.client_id,
        is_active=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    logger.info("user_registered", user_id=user.id, email=user.email, role=user.role)

    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


# ── login ─────────────────────────────────────────────────────────────────────
@router.post("/login", response_model=TokenPair)
async def login(
    payload: UserLogin,
    db: AsyncSession = Depends(get_db),
) -> TokenPair:
    """
    Login with email and password.
    Returns access token (15min) and refresh token (7 days).
    """
    user = (
        await db.execute(select(User).where(User.email == payload.email))
    ).scalar_one_or_none()

    # same error for wrong email or wrong password — prevents enumeration
    if user is None or not verify_password(payload.password, user.hashed_password):
        logger.warning("login_failed", email=payload.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        logger.warning("login_inactive_user", email=payload.email)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Contact support.",
        )

    logger.info("login_success", user_id=user.id, email=user.email)

    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


# ── refresh token ─────────────────────────────────────────────────────────────
@router.post("/refresh", response_model=TokenPair)
async def refresh(
    payload: RefreshRequest,         # FIX: use request body not raw string
    db: AsyncSession = Depends(get_db),
) -> TokenPair:
    """
    Get new token pair using refresh token.
    Validates user still exists and is active.
    """
    try:
        token_payload = decode_token(payload.refresh_token)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        )

    if token_payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )

    user_id = token_payload.get("sub")
    user = (
        await db.execute(select(User).where(User.id == int(user_id)))
    ).scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or deactivated.",
        )

    logger.info("token_refreshed", user_id=user.id)

    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


# ── get current user ──────────────────────────────────────────────────────────
@router.get("/me", response_model=UserOut)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserOut:
    """Get currently authenticated user profile."""
    return UserOut.model_validate(current_user, from_attributes=True)


# ── deactivate user ───────────────────────────────────────────────────────────
@router.patch("/{user_id}/deactivate", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """
    Deactivate a user account.
    Admins can deactivate any user.
    Owners can only deactivate viewers in their client.
    """
    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized.",
        )

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    if current_user.role == RoleEnum.owner and user.client_id != current_user.client_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot deactivate users from other clients.",
        )

    user.is_active = False
    await db.commit()

    logger.info("user_deactivated", user_id=user_id, by=current_user.id)

    # FIX: return Response object for 204 — no body allowed
    return Response(status_code=status.HTTP_204_NO_CONTENT)