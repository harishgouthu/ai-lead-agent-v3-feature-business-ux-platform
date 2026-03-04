from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.routers.clients import (
    create_client,
    deactivate_client,
    get_client,
    list_clients,
    update_client,
)
from app.db.models import RoleEnum
from app.schemas.client import ClientCreate, ClientUpdate


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._value if isinstance(self._value, list) else []


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def scalar_one(self):
        return len(self._rows)

    def scalars(self):
        return self

    def all(self):
        return self._rows


# =========================
# CREATE CLIENT
# =========================

@pytest.mark.asyncio
async def test_create_client_rejects_duplicate_slug_before_insert():
    payload = ClientCreate(
        name="Demo Clinic",
        owner_email="owner@example.com",
        slug="demo-clinic",
    )

    db = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult("existing-client-id")),
        add=Mock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        refresh=AsyncMock(),
        flush=AsyncMock(),
    )

    user = SimpleNamespace(role=RoleEnum.admin)

    with pytest.raises(HTTPException) as exc:
        await create_client(payload=payload, db=db, user=user)

    assert exc.value.status_code == 409
    assert exc.value.detail == "Client slug already exists."
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_create_client_rolls_back_when_duplicate_slug_race_happens():
    payload = ClientCreate(
        name="Demo Clinic",
        owner_email="owner@example.com",
        slug="demo-clinic",
    )

    db = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult(None)),
        add=Mock(),
        commit=AsyncMock(
            side_effect=IntegrityError("insert", {}, Exception("duplicate slug"))
        ),
        rollback=AsyncMock(),
        refresh=AsyncMock(),
        flush=AsyncMock(),
    )

    user = SimpleNamespace(role=RoleEnum.admin)

    with pytest.raises(HTTPException) as exc:
        await create_client(payload=payload, db=db, user=user)

    assert exc.value.status_code == 409
    assert exc.value.detail == "Client slug or owner email conflict."
    db.rollback.assert_awaited_once()


# =========================
# LIST CLIENTS
# =========================

@pytest.mark.asyncio
async def test_list_clients_requires_admin_role():
    db = AsyncMock()
    user = SimpleNamespace(role=RoleEnum.viewer)

    with pytest.raises(HTTPException) as exc:
        await list_clients(db=db, user=user)

    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_list_clients_returns_serialized_clients_for_admin():
    db = AsyncMock()
    db.execute.return_value = _Rows(
        [
            SimpleNamespace(
                id="c-1",
                name="Demo Clinic",
                slug="demo-clinic",
                system_prompt="",
                bot_tone="professional",
                language="en",
                fallback_message="Our team will contact you soon.",
                lead_capture_mode="intent",
                required_lead_fields=[],
                working_hours={},
                notification_config={},
                allowed_origins=[],
                is_active=True,
                created_at="2024-01-01T00:00:00",
                updated_at="2024-01-01T00:00:00",
            ),
        ]
    )

    user = SimpleNamespace(role=RoleEnum.admin)

    out = await list_clients(skip=0, limit=50, db=db, user=user)

    assert out.total == 1
    assert len(out.items) == 1
    assert out.items[0].slug == "demo-clinic"


# =========================
# GET CLIENT
# =========================

@pytest.mark.asyncio
async def test_get_client_owner_can_access_own_client():
    client = SimpleNamespace(
        id="c-1",
        name="Demo Clinic",
        slug="demo-clinic",
        system_prompt="",
        bot_tone="professional",
        language="en",
        fallback_message="Our team will contact you soon.",
        lead_capture_mode="intent",
        required_lead_fields=[],
        working_hours={},
        notification_config={},
        allowed_origins=[],
        is_active=True,
        created_at="2024-01-01T00:00:00",
        updated_at="2024-01-01T00:00:00",
    )

    db = SimpleNamespace(execute=AsyncMock(return_value=_ScalarResult(client)))
    user = SimpleNamespace(role=RoleEnum.owner, client_id="c-1")

    out = await get_client(client_id="c-1", db=db, user=user)

    assert out.id == "c-1"


@pytest.mark.asyncio
async def test_get_client_denies_owner_for_other_client():
    client = SimpleNamespace(id="c-2")
    db = SimpleNamespace(execute=AsyncMock(return_value=_ScalarResult(client)))
    user = SimpleNamespace(role=RoleEnum.owner, client_id="c-1")

    with pytest.raises(HTTPException) as exc:
        await get_client(client_id="c-2", db=db, user=user)

    assert exc.value.status_code == 403


# =========================
# UPDATE CLIENT
# =========================

@pytest.mark.asyncio
async def test_update_client_rejects_duplicate_slug():
    client = SimpleNamespace(id="c-1", slug="old")

    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _ScalarResult(client),     # existing client
                _ScalarResult("c-2"),      # duplicate slug detected
            ]
        ),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        refresh=AsyncMock(),
        flush=AsyncMock(),
    )

    user = SimpleNamespace(role=RoleEnum.admin)

    with pytest.raises(HTTPException) as exc:
        await update_client(
            client_id="c-1",
            payload=ClientUpdate(slug="new-slug"),
            db=db,
            user=user,
        )

    assert exc.value.status_code == 409


# =========================
# DEACTIVATE CLIENT
# =========================

@pytest.mark.asyncio
async def test_deactivate_client_soft_deactivates_client():
    client = SimpleNamespace(id="c-1", is_active=True)

    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _ScalarResult(client),  # fetch client
                _ScalarResult([]),      # active sessions check
            ]
        ),
        commit=AsyncMock(),
    )

    user = SimpleNamespace(role=RoleEnum.admin)

    response = await deactivate_client(client_id="c-1", db=db, user=user)

    assert response.status_code == 204
    assert client.is_active is False
    db.commit.assert_awaited_once()
