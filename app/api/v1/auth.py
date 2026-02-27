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
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db
from app.schemas.user import RefreshRequest, TokenPair, UserCreate, UserLogin, UserOut

logger = structlog.get_logger(__name__)

router = APIRouter()


# ─────────────────────────────────────────────────────────────────────────────
# helpers
# ─────────────────────────────────────────────────────────────────────────────
def _normalize_email(email: str) -> str:
    """Normalize user email for consistent identity lookups."""
    return email.strip().lower()


# ─────────────────────────────────────────────────────────────────────────────
# register (production-grade multi-tenant)
# ─────────────────────────────────────────────────────────────────────────────
from sqlalchemy.exc import IntegrityError

from sqlalchemy.exc import IntegrityError


# ─────────────────────────────────────────────────────────────────────────────
# register (production-grade multi-tenant RBAC)
# ─────────────────────────────────────────────────────────────────────────────
from sqlalchemy.exc import IntegrityError


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TokenPair:
    """
    Multi-tenant user creation.

    Admin:
        - create admin (global)
        - create owner (creates new client automatically)
        - create viewer (inside existing client)

    Owner:
        - create viewer inside own tenant only
    """

    # ─────────────────────────────────────────────────────────────────────────
    # BASIC SECURITY CHECKS
    # ─────────────────────────────────────────────────────────────────────────
    if not current_user.is_active:
        raise HTTPException(
            status_code=403,
            detail={"code": "ACCOUNT_INACTIVE", "message": "Account inactive."},
        )

    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(
            status_code=403,
            detail={"code": "NOT_AUTHORIZED", "message": "Permission denied."},
        )

    normalized_email = _normalize_email(payload.email)
    effective_client_id: str | None = None

    # ─────────────────────────────────────────────────────────────────────────
    # OWNER CREATOR RULES
    # ─────────────────────────────────────────────────────────────────────────
    if current_user.role == RoleEnum.owner:

        # owner can only create viewer
        if payload.role != RoleEnum.viewer:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "ROLE_NOT_ALLOWED",
                    "message": "Owners can only create viewer users.",
                },
            )

        if payload.client_id is not None:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "CLIENT_ID_FORBIDDEN",
                    "message": "Owners cannot specify client_id.",
                },
            )

        if not current_user.client_id:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "OWNER_TENANT_MISSING",
                    "message": "Owner has no tenant assigned.",
                },
            )

        effective_client_id = current_user.client_id

    # ─────────────────────────────────────────────────────────────────────────
    # ADMIN CREATOR RULES
    # ─────────────────────────────────────────────────────────────────────────
    elif current_user.role == RoleEnum.admin:

        # ── ADMIN → OWNER (creates new tenant)
        if payload.role == RoleEnum.owner:

            if payload.client_id is not None:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "CLIENT_ID_FORBIDDEN",
                        "message": "client_id must not be provided for owner.",
                    },
                )

            # create tenant automatically
            if not payload.company_name:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "COMPANY_NAME_REQUIRED",
                        "message": "company_name required for owner creation.",
                    },
                )

            new_client = Client(
                name=payload.company_name,
                slug=payload.company_name.lower().replace(" ", "-"),
            )

            db.add(new_client)
            await db.flush()  # get ID before commit

            effective_client_id = new_client.id

        # ── ADMIN → VIEWER (existing tenant)
        elif payload.role == RoleEnum.viewer:

            if not payload.client_id:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "CLIENT_REQUIRED",
                        "message": "client_id required for viewer.",
                        "field": "client_id",
                    },
                )

            client = (
                await db.execute(
                    select(Client).where(
                        Client.id == payload.client_id,
                        Client.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()

            if not client:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "INVALID_CLIENT",
                        "message": "Client not found or inactive.",
                    },
                )

            effective_client_id = payload.client_id

        # ── ADMIN → ADMIN (global)
        elif payload.role == RoleEnum.admin:

            if payload.client_id is not None:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "ADMIN_GLOBAL_ONLY",
                        "message": "Admins cannot belong to tenants.",
                    },
                )

            effective_client_id = None

    # ─────────────────────────────────────────────────────────────────────────
    # DUPLICATE EMAIL CHECK (TENANT SCOPED)
    # ─────────────────────────────────────────────────────────────────────────
    query = select(User).where(User.email == normalized_email)

    if effective_client_id is None:
        query = query.where(User.client_id.is_(None))
    else:
        query = query.where(User.client_id == effective_client_id)

    existing = (await db.execute(query)).scalar_one_or_none()

    if existing:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "EMAIL_ALREADY_EXISTS",
                "message": "User already exists in this tenant.",
                "field": "email",
            },
        )

    # ─────────────────────────────────────────────────────────────────────────
    # CREATE USER
    # ─────────────────────────────────────────────────────────────────────────
    user = User(
        email=normalized_email,
        hashed_password=hash_password(payload.password),
        role=payload.role,
        client_id=effective_client_id,
        is_active=True,
    )

    db.add(user)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=400,
            detail={
                "code": "EMAIL_ALREADY_EXISTS",
                "message": "User already exists in this tenant.",
                "field": "email",
            },
        )

    await db.refresh(user)

    # ─────────────────────────────────────────────────────────────────────────
    # AUDIT LOG
    # ─────────────────────────────────────────────────────────────────────────
    logger.info(
        "user_registered",
        created_user_id=user.id,
        role=user.role.value,
        tenant_id=user.client_id,
        created_by=current_user.id,
    )

    # ─────────────────────────────────────────────────────────────────────────
    # TOKEN RESPONSE
    # ─────────────────────────────────────────────────────────────────────────
    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )
# ─────────────────────────────────────────────────────────────────────────────
# login
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/login", response_model=TokenPair)
async def login(
    payload: UserLogin,
    db: AsyncSession = Depends(get_db),
) -> TokenPair:

    normalized_email = _normalize_email(payload.email)

    user = (
        await db.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.hashed_password):
        logger.warning("login_failed", email=normalized_email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Contact support.",
        )

    logger.info("login_success", user_id=user.id)

    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


# ─────────────────────────────────────────────────────────────────────────────
# refresh token
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/refresh", response_model=TokenPair)
async def refresh(
    payload: RefreshRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenPair:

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

    try:
        user_id = int(token_payload.get("sub"))
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
        )

    user = (
        await db.execute(select(User).where(User.id == user_id))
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


# ─────────────────────────────────────────────────────────────────────────────
# get current user
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(current_user, from_attributes=True)


# ─────────────────────────────────────────────────────────────────────────────
# deactivate user
# ─────────────────────────────────────────────────────────────────────────────
@router.patch("/{user_id}/deactivate", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:

    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(status_code=403, detail="Not authorized.")

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    if current_user.role == RoleEnum.owner:
        if user.client_id != current_user.client_id:
            raise HTTPException(
                status_code=403,
                detail="Cannot deactivate users from other clients.",
            )

        if user.role != RoleEnum.viewer:
            raise HTTPException(
                status_code=403,
                detail="Owners can only deactivate viewer users.",
            )

    if current_user.id == user.id:
        raise HTTPException(
            status_code=400,
            detail="You cannot deactivate your own account.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=400,
            detail="User already deactivated.",
        )

    user.is_active = False
    await db.commit()

    logger.info("user_deactivated", user_id=user_id, by=current_user.id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)