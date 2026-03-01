from __future__ import annotations

import re
import secrets

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_api_key,
    verify_password,
)
from app.db.models import Client, RoleEnum, User, RefreshToken
from app.db.session import get_db
from app.schemas.user import RefreshRequest, TokenPair, UserCreate, UserLogin, UserOut
from datetime import datetime, timezone
logger = structlog.get_logger(__name__)

router = APIRouter()

# safe comparison — handles both aware and naive datetimes from DB
def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt



def _normalize_email(email: str) -> str:
    """Normalize user email for consistent identity lookups."""
    return email.strip().lower()


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "tenant"


async def _build_unique_slug(db: AsyncSession, company_name: str) -> str:
    base_slug = _slugify(company_name)
    slug = base_slug
    index = 1
    while (
        await db.execute(select(Client.id).where(Client.slug == slug))
    ).scalar_one_or_none() is not None:
        index += 1
        slug = f"{base_slug}-{index}"
    return slug


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TokenPair:
    """
    Multi-tenant user creation.

    Admin:
        - create owner (creates new client automatically)

    Owner:
        - create viewer inside own tenant only
    """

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
    client_api_key: str | None = None

    if current_user.role == RoleEnum.owner:
        if payload.company_name is not None:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "COMPANY_NAME_FORBIDDEN",
                    "message": "company_name is not allowed when owner creates users.",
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

        target_role = RoleEnum.viewer
        effective_client_id = current_user.client_id

        existing = (
            await db.execute(
                select(User).where(
                    User.email == normalized_email,
                    User.client_id == effective_client_id,
                )
            )
        ).scalar_one_or_none()

    elif current_user.role == RoleEnum.admin:
        if not payload.company_name:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "COMPANY_NAME_REQUIRED",
                    "message": "company_name required for owner creation.",
                },
            )

        target_role = RoleEnum.owner

        # owner identities should remain globally unique across tenants
        existing = (
            await db.execute(
                select(User).where(
                    User.email == normalized_email,
                    User.role == RoleEnum.owner,
                )
            )
        ).scalar_one_or_none()

        if existing:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "OWNER_EMAIL_ALREADY_EXISTS",
                    "message": "Owner email already exists.",
                    "field": "email",
                },
            )

        client_api_key = secrets.token_urlsafe(32)
        new_client = Client(
            name=payload.company_name,
            slug=await _build_unique_slug(db, payload.company_name),
            api_key_hash=hash_api_key(client_api_key),
        )

        db.add(new_client)
        await db.flush()

        effective_client_id = new_client.id

    if existing:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "EMAIL_ALREADY_EXISTS",
                "message": "User already exists in this tenant.",
                "field": "email",
            },
        )

    user = User(
        email=normalized_email,
        hashed_password=hash_password(payload.password),
        role=target_role,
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

    logger.info(
        "user_registered",
        created_user_id=user.id,
        role=user.role.value,
        tenant_id=user.client_id,
        created_by=current_user.id,
    )

    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
        client_api_key=client_api_key,
    )

@router.post("/login", response_model=TokenPair)
async def login(
    payload: UserLogin,
    db: AsyncSession = Depends(get_db),
) -> TokenPair:

    normalized_email = _normalize_email(payload.email)
    client_api_key: str | None = None

    if payload.client_slug:
        # tenant user login by tenant slug
        user = (
            await db.execute(
                select(User)
                .join(Client, Client.id == User.client_id)
                .where(User.email == normalized_email)
                .where(Client.slug == payload.client_slug)
                .where(Client.is_active.is_(True))
            )
        ).scalar_one_or_none()
    else:
        # admin/owner login without tenant slug
        admin_or_owner_users = (
            await db.execute(
                select(User).where(
                    User.email == normalized_email,
                    User.role.in_([RoleEnum.admin, RoleEnum.owner]),
                )
            )
        ).scalars().all()

        if len(admin_or_owner_users) > 1:
            raise HTTPException(
                status_code=400,
                detail="Multiple accounts found. Please contact support.",
            )

        user = admin_or_owner_users[0] if admin_or_owner_users else None

        if user is None:
            raise HTTPException(
                status_code=400,
                detail="client_slug is required for viewer login.",
            )

    if user is None or not verify_password(payload.password, user.hashed_password):
        logger.warning("login_failed", email=normalized_email, slug=payload.client_slug)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Contact support.",
        )

    logger.info("login_success", user_id=user.id, tenant_id=user.client_id)

    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
        client_api_key=client_api_key,
    )

import hashlib

def _hash_token(raw_token: str) -> str:
    """SHA-256 hash a raw token for safe DB storage."""
    return hashlib.sha256(raw_token.encode()).hexdigest()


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

    # verify token exists in DB and is not revoked
    token_hash = _hash_token(payload.refresh_token)
    stored = (
        await db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
    ).scalar_one_or_none()

    # then in the check:
    if not stored or stored.revoked or _ensure_utc(stored.expires_at) < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token invalid or revoked.",
        )

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or deactivated.",
        )

    # rotate — revoke old token, issue new one
    stored.revoked = True

    new_refresh = create_refresh_token(str(user.id))
    new_token_payload = decode_token(new_refresh)
    expires_at = datetime.fromtimestamp(new_token_payload["exp"], tz=timezone.utc)

    db.add(RefreshToken(
        user_id=user.id,
        token_hash=_hash_token(new_refresh),
        expires_at=expires_at,
    ))

    await db.commit()

    logger.info("token_refreshed", user_id=user.id)

    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=new_refresh,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    payload: RefreshRequest,
    db: AsyncSession = Depends(get_db),
) -> Response:

    token_hash = _hash_token(payload.refresh_token)
    stored = (
        await db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
    ).scalar_one_or_none()

    if stored and not stored.revoked:
        stored.revoked = True
        await db.commit()
        logger.info("logout_success", user_id=stored.user_id)

    return Response(status_code=status.HTTP_204_NO_CONTENT)

@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(current_user, from_attributes=True)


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
