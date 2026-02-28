from types import SimpleNamespace
<<<<<<< HEAD
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.api.v1.clients import create_client
from app.db.models import RoleEnum
from app.schemas.client import ClientCreate


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_create_client_rejects_duplicate_slug_before_insert():
    payload = ClientCreate(name='Demo Clinic', slug='demo-clinic')
    db = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult('existing-client-id')),
        add=Mock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        refresh=AsyncMock(),
    )
    user = SimpleNamespace(role=RoleEnum.admin)

    with pytest.raises(HTTPException) as exc:
        await create_client(payload=payload, db=db, user=user)

    assert exc.value.status_code == 409
    assert exc.value.detail == 'Client slug already exists'
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_create_client_rolls_back_when_duplicate_slug_race_happens():
    payload = ClientCreate(name='Demo Clinic', slug='demo-clinic')
    db = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult(None)),
        add=Mock(),
        commit=AsyncMock(side_effect=IntegrityError('insert', {}, Exception('duplicate slug'))),
        rollback=AsyncMock(),
        refresh=AsyncMock(),
    )
    user = SimpleNamespace(role=RoleEnum.admin)

    with pytest.raises(HTTPException) as exc:
        await create_client(payload=payload, db=db, user=user)

    assert exc.value.status_code == 409
    assert exc.value.detail == 'Client slug already exists'
    db.rollback.assert_awaited_once()
=======
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.api.v1.clients import list_clients
from app.db.models import RoleEnum


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


@pytest.mark.asyncio
async def test_list_clients_requires_admin_role():
    db = AsyncMock()
    user = SimpleNamespace(role=RoleEnum.viewer)

    with pytest.raises(HTTPException) as exc:
        await list_clients(db=db, user=user)

    assert exc.value.status_code == 403
    assert exc.value.detail == 'Admin only'


@pytest.mark.asyncio
async def test_list_clients_returns_serialized_clients_for_admin():
    db = AsyncMock()
    db.execute.return_value = _Rows([
        SimpleNamespace(id='c-1', name='Demo Clinic', slug='demo-clinic', fallback_message='Our team will contact you soon.'),
    ])
    user = SimpleNamespace(role=RoleEnum.admin)

    out = await list_clients(db=db, user=user)

    assert len(out) == 1
    assert out[0].slug == 'demo-clinic'
>>>>>>> d1d304d (Enforce owner-led tenant creation flow and sync Postman)
