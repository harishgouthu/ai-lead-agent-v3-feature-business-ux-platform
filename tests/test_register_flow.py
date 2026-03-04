from datetime import timedelta

import pytest
from fastapi import HTTPException

import app.routers.auth as auth

from app.db.models import RefreshToken, RoleEnum, User
from app.routers.auth import login, logout, logout_all
from app.schemas.auth import LoginRequest, RefreshTokenRequest


class _ScalarsResult:
    def __init__(self, value):
        self._value = value

    def all(self):
        if isinstance(self._value, list):
            return self._value
        if self._value is None:
            return []
        return [self._value]


class _Result:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        if isinstance(self._value, list):
            return self._value[0] if len(self._value) == 1 else None
        return self._value

    def scalars(self):
        return _ScalarsResult(self._value)


class FakeDBSession:
    def __init__(self):
        self._execute_values = []

    def queue_execute_result(self, value):
        self._execute_values.append(value)

    async def execute(self, _query):
        value = self._execute_values.pop(0) if self._execute_values else None
        return _Result(value)

    def add(self, _obj):
        return None

    async def flush(self):
        return None

    async def rollback(self):
        return None

    async def commit(self):
        return None


@pytest.mark.asyncio
async def test_login_allows_admin_without_client_slug(monkeypatch):
    db = FakeDBSession()
    admin_user = User(
        id=21,
        email="admin@example.com",
        hashed_password="pw",
        role=RoleEnum.admin,
        client_id=None,
        is_active=True,
    )
    db.queue_execute_result(admin_user)

    async def _verify_password_async(plain, hashed):
        return plain == hashed

    monkeypatch.setattr(auth, "verify_password_async", _verify_password_async)

    result = await login(
        payload=LoginRequest(email="admin@example.com", password="pw"),
        db=db,
    )

    assert result.access_token


@pytest.mark.asyncio
async def test_login_rejects_viewer_without_client_slug(monkeypatch):
    db = FakeDBSession()
    db.queue_execute_result(None)  # admin lookup
    db.queue_execute_result([])  # non-admin fallback lookup

    async def _verify_password_async(plain, hashed):
        return plain == hashed

    monkeypatch.setattr(auth, "verify_password_async", _verify_password_async)

    with pytest.raises(HTTPException) as exc:
        await login(
            payload=LoginRequest(email="viewer@example.com", password="pw123456"),
            db=db,
        )

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid email or password."


@pytest.mark.asyncio
async def test_logout_revokes_current_refresh_token(monkeypatch):
    db = FakeDBSession()
    token = "refresh-token"
    db.queue_execute_result(
        RefreshToken(
            user_id=7,
            token_hash="x",
            revoked=False,
            expires_at=auth.datetime.now(auth.timezone.utc) + timedelta(minutes=5),
        )
    )
    monkeypatch.setattr(auth, "decode_token", lambda _token: {"type": "refresh", "sub": "7"})
    monkeypatch.setattr(auth, "_hash_token", lambda _raw: "x")
    current_user = User(
        id=7,
        email="u@example.com",
        hashed_password="unused",
        role=RoleEnum.viewer,
        client_id="tenant-1",
        is_active=True,
    )

    response = await logout(payload=RefreshTokenRequest(refresh_token=token), db=db, current_user=current_user)

    assert response.status_code == 204


@pytest.mark.asyncio
async def test_logout_all_revokes_all_user_tokens():
    db = FakeDBSession()
    current_user = User(
        id=8,
        email="u2@example.com",
        hashed_password="unused",
        role=RoleEnum.viewer,
        client_id="tenant-1",
        is_active=True,
    )

    response = await logout_all(db=db, current_user=current_user)

    assert response.status_code == 204


@pytest.mark.asyncio
async def test_logout_rejects_non_refresh_token(monkeypatch):
    db = FakeDBSession()
    monkeypatch.setattr(auth, "decode_token", lambda _token: {"type": "access", "sub": "7"})
    current_user = User(
        id=7,
        email="u@example.com",
        hashed_password="unused",
        role=RoleEnum.viewer,
        client_id="tenant-1",
        is_active=True,
    )

    with pytest.raises(HTTPException) as exc:
        await logout(payload=RefreshTokenRequest(refresh_token="bad-token"), db=db, current_user=current_user)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_logout_rejects_expired_stored_token(monkeypatch):
    db = FakeDBSession()
    monkeypatch.setattr(auth, "decode_token", lambda _token: {"type": "refresh", "sub": "7"})
    monkeypatch.setattr(auth, "_hash_token", lambda _raw: "x")
    expired = auth.datetime.now(auth.timezone.utc) - timedelta(minutes=1)
    db.queue_execute_result(RefreshToken(user_id=7, token_hash="x", revoked=False, expires_at=expired))
    current_user = User(
        id=7,
        email="u@example.com",
        hashed_password="unused",
        role=RoleEnum.viewer,
        client_id="tenant-1",
        is_active=True,
    )

    with pytest.raises(HTTPException) as exc:
        await logout(payload=RefreshTokenRequest(refresh_token="expired-token"), db=db, current_user=current_user)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_invite_rejects_admin_even_if_authenticated():
    db = FakeDBSession()
    current_user = User(
        id=1,
        email="admin@example.com",
        hashed_password="unused",
        role=RoleEnum.admin,
        client_id=None,
        is_active=True,
    )

    with pytest.raises(HTTPException) as exc:
        await auth.invite_viewer(payload=auth.InviteRequest(email="viewer@example.com"), db=db, current_user=current_user)

    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_accept_invite_rejects_tenant_mismatch(monkeypatch):
    db = FakeDBSession()
    pending_user = User(
        id=11,
        email="viewer@example.com",
        hashed_password="",
        role=RoleEnum.viewer,
        client_id="tenant-a",
        is_active=False,
    )
    db.queue_execute_result(pending_user)

    monkeypatch.setattr(auth, "decode_token", lambda _token: {"type": "invite", "sub": "11", "client_id": "tenant-b"})

    with pytest.raises(HTTPException) as exc:
        await auth.accept_invite(
            token="invite-token",
            body=auth.AcceptInvitePasswordRequest(password="new-pass-123"),
            db=db,
        )

    assert exc.value.status_code == 403
    assert exc.value.detail == "Invite token tenant mismatch."
