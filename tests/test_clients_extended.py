from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.db.models import RoleEnum
from app.routers.clients import deactivate_client, get_client, update_client
from app.schemas.client import ClientUpdate


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._value if isinstance(self._value, list) else []


@pytest.mark.asyncio
async def test_get_client_owner_can_view_own_client():
    client = SimpleNamespace(
        id="tenant-1",
        name="Tenant",
        slug="tenant",
        system_prompt="",
        bot_tone="professional",
        language="en",
        fallback_message="fallback",
        lead_capture_mode="intent",
        required_lead_fields=[],
        working_hours={},
        notification_config={},
        allowed_origins=[],
        is_active=True,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    db = SimpleNamespace(execute=AsyncMock(return_value=_Result(client)))
    user = SimpleNamespace(role=RoleEnum.owner, client_id="tenant-1")

    out = await get_client("tenant-1", db=db, user=user)
    assert out.id == "tenant-1"


@pytest.mark.asyncio
async def test_update_client_rejects_unauthorized_owner():
    client = SimpleNamespace(id="tenant-1", slug="tenant", is_active=True)
    db = SimpleNamespace(execute=AsyncMock(return_value=_Result(client)))
    user = SimpleNamespace(role=RoleEnum.owner, client_id="other")

    with pytest.raises(HTTPException) as exc:
        await update_client("tenant-1", ClientUpdate(name="New"), db=db, user=user)

    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_deactivate_client_marks_inactive():
    client = SimpleNamespace(id="tenant-1", slug="tenant", is_active=True)
    db = SimpleNamespace(
        execute=AsyncMock(side_effect=[_Result(client), _Result([])]),
        commit=AsyncMock(),
    )
    user = SimpleNamespace(role=RoleEnum.admin, client_id=None)

    response = await deactivate_client("tenant-1", db=db, user=user)

    assert response.status_code == 204
    assert client.is_active is False
    db.commit.assert_awaited_once()
