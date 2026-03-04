# from __future__ import annotations
#
# import hashlib
# import re
# import secrets
# from datetime import datetime, timezone
#
# from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
# from fastapi.params import Depends as DependsParam
# from pydantic import BaseModel, ConfigDict
# from sqlalchemy import select, update
# from sqlalchemy.exc import IntegrityError
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.dependencies import get_current_user
# from app.core.security import (
#     create_access_token,
#     create_refresh_token,
#     decode_token,
#     hash_api_key,
#     hash_password_async,
#     verify_password_async,
# )
# from app.db.models import Client, RefreshToken, RoleEnum, User
# from app.db.session import get_db
# from app.schemas.auth import (
#     AccessRefreshTokenResponse,
#     LoginRequest,
#     RefreshTokenRequest,
#     RegisterRequest,
#     UserResponse,
# )
#
# router = APIRouter(prefix="/auth", tags=["auth"])
#
#
# class MeWithClientResponse(BaseModel):
#     user: UserResponse
#     client: dict | None
#
#     model_config = ConfigDict(extra="forbid")
#
#
# def _normalize_email(email: str) -> str:
#     return email.strip().lower()
#
#
# def _hash_token(raw_token: str) -> str:
#     return hashlib.sha256(raw_token.encode()).hexdigest()
#
#
# def _slugify(value: str) -> str:
#     slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
#     return slug or "tenant"
#
#
# async def _build_unique_slug(db: AsyncSession, company_name: str) -> str:
#     base = _slugify(company_name)
#     slug = base
#     i = 1
#     while (await db.execute(select(Client.id).where(Client.slug == slug))).scalar_one_or_none() is not None:
#         i += 1
#         slug = f"{base}-{i}"
#     return slug
#
#
# async def _issue_tokens_for_user(db: AsyncSession, user: User) -> AccessRefreshTokenResponse:
#     access = create_access_token(str(user.id))
#     refresh = create_refresh_token(str(user.id))
#     payload = decode_token(refresh)
#     expires_at = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
#
#     db.add(
#         RefreshToken(
#             user_id=user.id,
#             token_hash=_hash_token(refresh),
#             expires_at=expires_at,
#             revoked=False,
#         )
#     )
#     return AccessRefreshTokenResponse(access_token=access, refresh_token=refresh)
#
#
# @router.post("/login", response_model=AccessRefreshTokenResponse)
# async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> AccessRefreshTokenResponse:
#     normalized_email = _normalize_email(payload.email)
#
#     if payload.client_slug:
#         client = (
#             await db.execute(
#                 select(Client).where(Client.slug == payload.client_slug, Client.is_active.is_(True))
#             )
#         ).scalar_one_or_none()
#         if client is None:
#             raise HTTPException(status_code=401, detail="Invalid email or password.")
#
#         user = (
#             await db.execute(
#                 select(User).where(User.email == normalized_email, User.client_id == client.id)
#             )
#         ).scalar_one_or_none()
#     else:
#         users = (
#             await db.execute(
#                 select(User).where(
#                     User.email == normalized_email,
#                     User.role.in_([RoleEnum.admin, RoleEnum.owner]),
#                 )
#             )
#         ).scalars().all()
#         if len(users) > 1:
#             raise HTTPException(status_code=400, detail="Multiple accounts found. Please contact support.")
#         user = users[0] if users else None
#         if user is None:
#             raise HTTPException(status_code=400, detail="client_slug is required for viewer login.")
#
#     if user is None or not await verify_password_async(payload.password, user.hashed_password):
#         raise HTTPException(status_code=401, detail="Invalid email or password.")
#
#     if not user.is_active:
#         raise HTTPException(status_code=403, detail="Account is deactivated.")
#
#     token_pair = await _issue_tokens_for_user(db, user)
#     await db.commit()
#     return token_pair
#
#
# @router.post("/register", response_model=AccessRefreshTokenResponse, status_code=status.HTTP_201_CREATED)
# async def register(
#     payload: RegisterRequest,
#     db: AsyncSession = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ) -> AccessRefreshTokenResponse:
#     if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
#         raise HTTPException(status_code=403, detail={"code": "NOT_AUTHORIZED", "message": "Permission denied."})
#
#     normalized_email = _normalize_email(payload.email)
#
#     if current_user.role == RoleEnum.admin:
#         if not payload.company_name:
#             raise HTTPException(status_code=400, detail={"code": "COMPANY_NAME_REQUIRED", "message": "company_name required for owner creation."})
#         existing = (
#             await db.execute(select(User).where(User.email == normalized_email, User.role == RoleEnum.owner))
#         ).scalar_one_or_none()
#         if existing:
#             raise HTTPException(status_code=400, detail={"code": "OWNER_EMAIL_ALREADY_EXISTS", "message": "Owner email already exists.", "field": "email"})
#
#         client_api_key = secrets.token_urlsafe(32)
#         new_client = Client(
#             name=payload.company_name,
#             slug=await _build_unique_slug(db, payload.company_name),
#             api_key_hash=hash_api_key(client_api_key),
#             required_lead_fields=[],
#         )
#         db.add(new_client)
#         await db.flush()
#         new_user = User(
#             email=normalized_email,
#             hashed_password=await hash_password_async(payload.password),
#             role=RoleEnum.owner,
#             client_id=new_client.id,
#             is_active=True,
#         )
#     else:
#         if not current_user.client_id:
#             raise HTTPException(status_code=400, detail={"code": "OWNER_TENANT_MISSING", "message": "Owner has no tenant assigned."})
#         existing = (
#             await db.execute(select(User).where(User.email == normalized_email, User.client_id == current_user.client_id))
#         ).scalar_one_or_none()
#         if existing:
#             raise HTTPException(status_code=400, detail={"code": "EMAIL_ALREADY_EXISTS", "message": "User already exists in this tenant.", "field": "email"})
#         new_user = User(
#             email=normalized_email,
#             hashed_password=await hash_password_async(payload.password),
#             role=RoleEnum.viewer,
#             client_id=current_user.client_id,
#             is_active=True,
#         )
#
#     db.add(new_user)
#     await db.flush()
#     token_pair = await _issue_tokens_for_user(db, new_user)
#     try:
#         await db.commit()
#     except IntegrityError:
#         await db.rollback()
#         raise HTTPException(status_code=400, detail={"code": "EMAIL_ALREADY_EXISTS", "message": "User already exists in this tenant.", "field": "email"})
#
#     return token_pair
#
#
# @router.post("/refresh", response_model=AccessRefreshTokenResponse)
# async def refresh(payload: RefreshTokenRequest, db: AsyncSession = Depends(get_db)) -> AccessRefreshTokenResponse:
#     try:
#         token_payload = decode_token(payload.refresh_token)
#     except ValueError:
#         raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")
#
#     if token_payload.get("type") != "refresh":
#         raise HTTPException(status_code=401, detail="Invalid token type.")
#
#     try:
#         user_id = int(token_payload.get("sub"))
#     except (TypeError, ValueError):
#         raise HTTPException(status_code=401, detail="Invalid token payload.")
#
#     stored = (
#         await db.execute(select(RefreshToken).where(RefreshToken.token_hash == _hash_token(payload.refresh_token)))
#     ).scalar_one_or_none()
#
#     if (
#         stored is None
#         or stored.revoked
#         or stored.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc)
#     ):
#         raise HTTPException(status_code=401, detail="Refresh token invalid or revoked.")
#
#     user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
#     if user is None or not user.is_active:
#         raise HTTPException(status_code=401, detail="User not found or deactivated.")
#
#     stored.revoked = True
#     new_pair = await _issue_tokens_for_user(db, user)
#     await db.commit()
#     return new_pair
#
#
#
#
# @router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
# async def logout(
#     payload: RefreshTokenRequest,
#     db: AsyncSession = Depends(get_db),
#     current_user: User | None = Depends(get_current_user),
# ) -> Response:
#     if isinstance(current_user, DependsParam):
#         current_user = None
#
#     if current_user is not None:
#         try:
#             token_payload = decode_token(payload.refresh_token)
#         except ValueError:
#             raise HTTPException(status_code=401, detail="Refresh token invalid or revoked.")
#
#         if token_payload.get("type") != "refresh":
#             raise HTTPException(status_code=401, detail="Invalid token type.")
#
#         try:
#             token_user_id = int(token_payload.get("sub"))
#         except (TypeError, ValueError):
#             raise HTTPException(status_code=401, detail="Invalid token payload.")
#
#         if token_user_id != current_user.id:
#             raise HTTPException(status_code=401, detail="Refresh token invalid or revoked.")
#
#     stored = (
#         await db.execute(select(RefreshToken).where(RefreshToken.token_hash == _hash_token(payload.refresh_token)))
#     ).scalar_one_or_none()
#
#     if (
#         stored is None
#         or (current_user is not None and getattr(stored, "user_id", None) != current_user.id)
#         or getattr(stored, "revoked", False)
#         or (
#             getattr(stored, "expires_at", None) is not None
#             and stored.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc)
#         )
#     ):
#         raise HTTPException(status_code=401, detail="Refresh token invalid or revoked.")
#
#     stored.revoked = True
#     await db.commit()
#     return Response(status_code=status.HTTP_204_NO_CONTENT)
#
# @router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
# async def logout_all(
#     db: AsyncSession = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ) -> Response:
#     await db.execute(
#         update(RefreshToken)
#         .where(RefreshToken.user_id == current_user.id, RefreshToken.revoked.is_(False))
#         .values(revoked=True)
#     )
#     await db.commit()
#     return Response(status_code=status.HTTP_204_NO_CONTENT)
#
# @router.get("/me", response_model=MeWithClientResponse)
# async def get_me(
#     db: AsyncSession = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ) -> MeWithClientResponse:
#     client_payload = None
#     if current_user.client_id:
#         client = (
#             await db.execute(select(Client).where(Client.id == current_user.client_id))
#         ).scalar_one_or_none()
#         if client:
#             client_payload = {
#                 "id": client.id,
#                 "name": client.name,
#                 "slug": client.slug,
#                 "required_lead_fields": client.required_lead_fields,
#                 "is_active": client.is_active,
#             }
#
#     return MeWithClientResponse(
#         user=UserResponse.model_validate(current_user),
#         client=client_payload,
#     )
#
#
# @router.patch("/{user_id}/deactivate", status_code=status.HTTP_204_NO_CONTENT)
# async def deactivate_user(
#     user_id: int,
#     db: AsyncSession = Depends(get_db),
#     current_user: User = Depends(get_current_user),
# ) -> Response:
#     if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
#         raise HTTPException(status_code=403, detail="Not authorized.")
#
#     user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
#     if user is None:
#         raise HTTPException(status_code=404, detail="User not found.")
#
#     if current_user.role == RoleEnum.owner:
#         if user.client_id != current_user.client_id:
#             raise HTTPException(status_code=403, detail="Cannot deactivate users from other clients.")
#         if user.role != RoleEnum.viewer:
#             raise HTTPException(status_code=403, detail="Owners can only deactivate viewer users.")
#
#     if current_user.id == user.id:
#         raise HTTPException(status_code=400, detail="You cannot deactivate your own account.")
#
#     user.is_active = False
#     await db.execute(
#         update(RefreshToken)
#         .where(RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False))
#         .values(revoked=True)
#     )
#     await db.commit()
#
#     return Response(status_code=status.HTTP_204_NO_CONTENT)


from __future__ import annotations

"""
auth.py — Authentication & User Management Router

Real-world flow:
  1. POST /auth/login              — All roles login here (admin, owner, viewer)
  2. POST /auth/refresh            — Rotate refresh token
  3. POST /auth/logout             — Revoke single refresh token
  4. POST /auth/logout-all         — Revoke all refresh tokens for current user
  5. GET  /auth/me                 — Get current user + client info
  6. POST /auth/invite             — Owner invites a viewer (sends invite token)
  7. POST /auth/accept-invite      — Viewer accepts invite, sets password
  8. PATCH /auth/{user_id}/deactivate — Admin/Owner deactivates a user

Roles:
  admin  — platform superadmin, no client_id, manages all tenants
  owner  — tenant admin, scoped to one client, created by admin via /clients
  viewer — team member, scoped to one client, invited by owner via /auth/invite
"""

import hashlib
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.security import (
    create_access_token,
    create_invite_token,
    create_refresh_token,
    decode_token,
    hash_password_async,
    verify_password_async,
)
from app.db.models import Client, RefreshToken, RoleEnum, User
from app.db.session import get_db
from app.schemas.auth import (
    AccessRefreshTokenResponse,
    LoginRequest,
    RefreshTokenRequest,
    UserResponse,
)
from app.services.email import email_service

router = APIRouter(prefix="/auth", tags=["auth"])


# ── helpers ────────────────────────────────────────────────────────────────────

class MeWithClientResponse(BaseModel):
    user: UserResponse
    client: dict | None
    model_config = ConfigDict(extra="forbid")


class InviteRequest(BaseModel):
    """Owner invites a viewer to their tenant."""
    email: EmailStr


class AcceptInviteRequest(BaseModel):
    """Viewer sets their password when accepting an invite."""
    password: str


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode()).hexdigest()


async def _issue_tokens_for_user(db: AsyncSession, user: User) -> AccessRefreshTokenResponse:
    """Create access + refresh tokens and persist the refresh token hash."""
    access = create_access_token(str(user.id))
    refresh = create_refresh_token(str(user.id))
    payload = decode_token(refresh)
    expires_at = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)

    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=_hash_token(refresh),
            expires_at=expires_at,
            revoked=False,
        )
    )
    return AccessRefreshTokenResponse(access_token=access, refresh_token=refresh)


# ── login ──────────────────────────────────────────────────────────────────────

@router.post("/login", response_model=AccessRefreshTokenResponse)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AccessRefreshTokenResponse:
    """
    Unified login for all roles.

    - admin  → email only (no client_slug needed)
    - owner  → email + client_slug
    - viewer → email + client_slug

    Always return the same 401 for wrong credentials to prevent user enumeration.
    """
    normalized_email = _normalize_email(payload.email)
    INVALID_CREDENTIALS = HTTPException(status_code=401, detail="Invalid email or password.")

    if payload.client_slug:
        # Tenant-scoped login (owner or viewer)
        client = (
            await db.execute(
                select(Client).where(
                    Client.slug == payload.client_slug,
                    Client.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()

        # Return same error — don't reveal whether slug exists
        if client is None:
            raise INVALID_CREDENTIALS

        user = (
            await db.execute(
                select(User).where(
                    User.email == normalized_email,
                    User.client_id == client.id,
                    User.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()

    else:
        # Platform admin login only — no slug required
        user = (
            await db.execute(
                select(User).where(
                    User.email == normalized_email,
                    User.role == RoleEnum.admin,
                    User.client_id.is_(None),
                    User.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()

        if user is None:
            # Prevent leaking "you need a slug" — just invalid credentials
            raise INVALID_CREDENTIALS

    if user is None or not await verify_password_async(payload.password, user.hashed_password):
        raise INVALID_CREDENTIALS

    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is deactivated.")

    token_pair = await _issue_tokens_for_user(db, user)
    await db.commit()
    return token_pair


# ── token lifecycle ────────────────────────────────────────────────────────────

@router.post("/refresh", response_model=AccessRefreshTokenResponse)
async def refresh(
    payload: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
) -> AccessRefreshTokenResponse:
    """Rotate refresh token — revoke old, issue new pair."""
    try:
        token_payload = decode_token(payload.refresh_token)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")

    if token_payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid token type.")

    try:
        user_id = int(token_payload["sub"])
    except (TypeError, ValueError, KeyError):
        raise HTTPException(status_code=401, detail="Invalid token payload.")

    stored = (
        await db.execute(
            select(RefreshToken).where(
                RefreshToken.token_hash == _hash_token(payload.refresh_token)
            )
        )
    ).scalar_one_or_none()

    if (
        stored is None
        or stored.revoked
        or stored.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc)
    ):
        raise HTTPException(status_code=401, detail="Refresh token invalid or revoked.")

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()

    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or deactivated.")

    # Revoke old token and issue new pair
    stored.revoked = True
    new_pair = await _issue_tokens_for_user(db, user)
    await db.commit()
    return new_pair


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    payload: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """
    Revoke a single refresh token.
    Requires valid access token — the refresh token must belong to the caller.
    """
    stored = (
        await db.execute(
            select(RefreshToken).where(
                RefreshToken.token_hash == _hash_token(payload.refresh_token),
                RefreshToken.user_id == current_user.id,  # ownership enforced here
            )
        )
    ).scalar_one_or_none()

    if (
        stored is None
        or stored.revoked
        or stored.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc)
    ):
        raise HTTPException(status_code=401, detail="Refresh token invalid or revoked.")

    stored.revoked = True
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Revoke all refresh tokens for the current user (all devices)."""
    await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == current_user.id,
            RefreshToken.revoked.is_(False),
        )
        .values(revoked=True)
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── current user ───────────────────────────────────────────────────────────────

@router.get("/me", response_model=MeWithClientResponse)
async def get_me(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MeWithClientResponse:
    """Return current user profile + their tenant info if scoped."""
    client_payload = None
    if current_user.client_id:
        client = (
            await db.execute(
                select(Client).where(Client.id == current_user.client_id)
            )
        ).scalar_one_or_none()
        if client:
            client_payload = {
                "id": client.id,
                "name": client.name,
                "slug": client.slug,
                "required_lead_fields": client.required_lead_fields,
                "is_active": client.is_active,
            }

    return MeWithClientResponse(
        user=UserResponse.model_validate(current_user),
        client=client_payload,
    )




@router.post("/invite", status_code=status.HTTP_204_NO_CONTENT)
async def invite_viewer(
    payload: InviteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """
    Owner invites a viewer to their tenant.
    - Creates user in inactive state (no password yet)
    - Generates signed invite token (48hr expiry)
    - Sends invite email via Brevo
    """
    if current_user.role != RoleEnum.owner:
        raise HTTPException(status_code=403, detail="Only owners can invite team members.")

    if not current_user.client_id:
        raise HTTPException(status_code=400, detail="Owner has no tenant assigned.")

    client_id = current_user.client_id
    normalized_email = _normalize_email(payload.email)

    # Fetch client so we have tenant name for the email
    client = (
        await db.execute(select(Client).where(Client.id == client_id))
    ).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    # Check not already a member
    existing = (
        await db.execute(
            select(User).where(
                User.email == normalized_email,
                User.client_id == client_id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=409,
            detail={"code": "USER_ALREADY_EXISTS", "message": "User already exists in this tenant."},
        )

    # Create user in pending/inactive state — no password until invite accepted
    new_user = User(
        email=normalized_email,
        hashed_password="",
        role=RoleEnum.viewer,
        client_id=client_id,
        is_active=False,
    )
    db.add(new_user)

    try:
        await db.flush()  # get new_user.id before commit
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "USER_ALREADY_EXISTS", "message": "User already exists in this tenant."},
        )

    # Generate invite token ONCE after flush (user_id now exists)
    invite_token = create_invite_token(user_id=new_user.id, client_id=client_id)

    await db.commit()

    # Send invite email — fire after commit so user is persisted
    await email_service.send_viewer_invite(
        to_email=normalized_email,
        invite_token=invite_token,
        tenant_name=client.name,
        invited_by=current_user.email,
    )

    return Response(status_code=status.HTTP_204_NO_CONTENT)


class AcceptInvitePasswordRequest(BaseModel):
    password: str


@router.post("/accept-invite", response_model=AccessRefreshTokenResponse)
async def accept_invite(
    token: str = Query(...),
    body: AcceptInvitePasswordRequest = Body(...),
    db: AsyncSession = Depends(get_db),
) -> AccessRefreshTokenResponse:
    """
    Viewer accepts invite by providing their invite token + chosen password.
    Activates the account and issues tokens so they're immediately logged in.
    """
    try:
        token_payload = decode_token(token)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid or expired invite token.")

    if token_payload.get("type") != "invite":
        raise HTTPException(status_code=400, detail="Invalid token type.")

    try:
        user_id = int(token_payload["sub"])
    except (TypeError, ValueError, KeyError):
        raise HTTPException(status_code=400, detail="Invalid token payload.")

    token_client_id = token_payload.get("client_id")
    if not token_client_id:
        raise HTTPException(status_code=400, detail="Invalid token payload.")

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()

    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")

    if user.is_active:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INVITE_ALREADY_ACCEPTED",
                "message": "Invite already accepted."
            },
        )

    if str(user.client_id) != str(token_client_id):
        raise HTTPException(status_code=403, detail="Invite token tenant mismatch.")

    user.hashed_password = await hash_password_async(body.password)
    user.is_active = True

    token_pair = await _issue_tokens_for_user(db, user)
    await db.commit()

    return token_pair

# ── user management ────────────────────────────────────────────────────────────

@router.patch("/{user_id}/deactivate", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """
    Deactivate a user account and revoke all their tokens.

    - Admin can deactivate any user
    - Owner can only deactivate viewers within their own tenant
    - Nobody can deactivate themselves
    """
    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(status_code=403, detail="Not authorized.")

    if current_user.id == user_id:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account.")

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()

    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")

    if current_user.role == RoleEnum.owner:
        if user.client_id != current_user.client_id:
            raise HTTPException(status_code=403, detail="Cannot deactivate users from other tenants.")
        if user.role != RoleEnum.viewer:
            raise HTTPException(status_code=403, detail="Owners can only deactivate viewer accounts.")

    user.is_active = False

    # Invalidate all active sessions
    await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user.id,
            RefreshToken.revoked.is_(False),
        )
        .values(revoked=True)
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
