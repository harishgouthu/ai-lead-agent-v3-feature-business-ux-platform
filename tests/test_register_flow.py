from datetime import timedelta
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import app.routers.auth as auth

from app.routers.auth import login, logout, logout_all, register
from app.db.models import RefreshToken, RoleEnum, User
from app.schemas.auth import LoginRequest, RefreshTokenRequest, RegisterRequest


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
        self.added = []
        self._execute_values = []

    def queue_execute_result(self, value):
        self._execute_values.append(value)

    async def execute(self, _query):
        value = self._execute_values.pop(0) if self._execute_values else None
        return _Result(value)

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        return None

    async def commit(self):
        return None

    async def rollback(self):
        return None

    async def refresh(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = 999


@pytest.mark.asyncio
async def test_admin_register_creates_owner_user_and_client():
    db = FakeDBSession()
    db.queue_execute_result(None)  # owner exists lookup
    db.queue_execute_result(None)  # unique slug lookup

    admin_user = User(
        id=1,
        email="admin@example.com",
        hashed_password="unused",
        role=RoleEnum.admin,
        client_id=None,
        is_active=True,
    )

    payload = RegisterRequest(
        email="owner@example.com",
        password="StrongPass123",
        company_name="Acme Corp",
    )

    tokens = await register(payload=payload, db=db, current_user=admin_user)

    created_client = db.added[0]
    created_user = db.added[1]

    assert created_user.role == RoleEnum.owner
    assert created_user.client_id == created_client.id
    assert tokens.access_token
    assert not hasattr(tokens, "client_api_key")



@pytest.mark.asyncio
async def test_owner_register_creates_viewer_user_without_company_name():
    db = FakeDBSession()
    db.queue_execute_result(None)  # email exists in tenant lookup

    owner_user = User(
        id=2,
        email="owner@example.com",
        hashed_password="unused",
        role=RoleEnum.owner,
        client_id="tenant-1",
        is_active=True,
    )

    payload = RegisterRequest(
        email="viewer@example.com",
        password="StrongPass123",
    )


    tokens = await register(payload=payload, db=db, current_user=owner_user)

    created_user = db.added[0]
    assert not hasattr(tokens, "client_api_key")


    await register(payload=payload, db=db, current_user=owner_user)

    created_user = db.added[0]


    assert created_user.role == RoleEnum.viewer
    assert created_user.client_id == "tenant-1"


@pytest.mark.asyncio
async def test_admin_register_requires_company_name():
    db = FakeDBSession()
    admin_user = User(
        id=3,
        email="admin@example.com",
        hashed_password="unused",
        role=RoleEnum.admin,
        client_id=None,
        is_active=True,
    )

    payload = RegisterRequest(email="owner2@example.com", password="StrongPass123")

    with pytest.raises(HTTPException) as exc:
        await register(payload=payload, db=db, current_user=admin_user)

    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "COMPANY_NAME_REQUIRED"


@pytest.mark.asyncio
async def test_admin_register_rejects_duplicate_owner_email_globally():
    db = FakeDBSession()
    existing_owner = User(
        id=11,
        email="owner@example.com",
        hashed_password="unused",
        role=RoleEnum.owner,
        client_id="tenant-existing",
        is_active=True,
    )
    db.queue_execute_result(existing_owner)  # owner exists lookup

    admin_user = User(
        id=4,
        email="admin@example.com",
        hashed_password="unused",
        role=RoleEnum.admin,
        client_id=None,
        is_active=True,
    )

    with pytest.raises(HTTPException) as exc:
        await register(
            payload=RegisterRequest(
                email="owner@example.com",
                password="StrongPass123",
                company_name="Another Corp",
            ),
            db=db,
            current_user=admin_user,
        )

    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "OWNER_EMAIL_ALREADY_EXISTS"


@pytest.mark.asyncio
async def test_login_allows_owner_without_client_slug(monkeypatch):
    db = FakeDBSession()
    owner_user = User(
        id=21,
        email="owner@example.com",
        hashed_password="pw",
        role=RoleEnum.owner,
        client_id="tenant-1",
        is_active=True,
    )
    db.queue_execute_result([owner_user])

    
    async def _verify_password_async(plain, hashed):
        return plain == hashed

    monkeypatch.setattr(auth, "verify_password_async", _verify_password_async)

    result = await login(
        payload=LoginRequest(email="owner@example.com", password="pw"),
        db=db,
    )

    assert result.access_token


@pytest.mark.asyncio
async def test_login_requires_client_slug_for_viewer(monkeypatch):
    db = FakeDBSession()
    db.queue_execute_result([])
    
    async def _verify_password_async(plain, hashed):
        return plain == hashed

    monkeypatch.setattr(auth, "verify_password_async", _verify_password_async)

    with pytest.raises(HTTPException) as exc:
        await login(
            payload=LoginRequest(email="viewer@example.com", password="pw123456"),
            db=db,
        )

    assert exc.value.status_code == 400
    assert "client_slug" in exc.value.detail




@pytest.mark.asyncio
async def test_logout_revokes_current_refresh_token(monkeypatch):
    db = FakeDBSession()
    token = 'refresh-token'
    db.queue_execute_result(RefreshToken(user_id=7, token_hash='x', revoked=False, expires_at=auth.datetime.now(auth.timezone.utc) + timedelta(minutes=5)))
    monkeypatch.setattr(auth, 'decode_token', lambda _token: {'type': 'refresh', 'sub': '7'})
    monkeypatch.setattr(auth, '_hash_token', lambda raw: 'x')
    current_user = User(id=7, email='u@example.com', hashed_password='unused', role=RoleEnum.viewer, client_id='tenant-1', is_active=True)

    response = await logout(payload=RefreshTokenRequest(refresh_token=token), db=db, current_user=current_user)

    assert response.status_code == 204
    assert db._execute_values == []


@pytest.mark.asyncio
async def test_logout_all_revokes_all_user_tokens():
    db = FakeDBSession()
    current_user = User(id=8, email='u2@example.com', hashed_password='unused', role=RoleEnum.viewer, client_id='tenant-1', is_active=True)

    response = await logout_all(db=db, current_user=current_user)

    assert response.status_code == 204


@pytest.mark.asyncio
async def test_logout_rejects_non_refresh_token(monkeypatch):
    db = FakeDBSession()
    monkeypatch.setattr(auth, 'decode_token', lambda _token: {'type': 'access', 'sub': '7'})
    current_user = User(id=7, email='u@example.com', hashed_password='unused', role=RoleEnum.viewer, client_id='tenant-1', is_active=True)

    with pytest.raises(HTTPException) as exc:
        await logout(payload=RefreshTokenRequest(refresh_token='bad-token'), db=db, current_user=current_user)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_logout_rejects_expired_stored_token(monkeypatch):
    db = FakeDBSession()
    monkeypatch.setattr(auth, 'decode_token', lambda _token: {'type': 'refresh', 'sub': '7'})
    monkeypatch.setattr(auth, '_hash_token', lambda _raw: 'x')
    expired = auth.datetime.now(auth.timezone.utc) - timedelta(minutes=1)
    db.queue_execute_result(RefreshToken(user_id=7, token_hash='x', revoked=False, expires_at=expired))
    current_user = User(id=7, email='u@example.com', hashed_password='unused', role=RoleEnum.viewer, client_id='tenant-1', is_active=True)

    with pytest.raises(HTTPException) as exc:
        await logout(payload=RefreshTokenRequest(refresh_token='expired-token'), db=db, current_user=current_user)

    assert exc.value.status_code == 401
