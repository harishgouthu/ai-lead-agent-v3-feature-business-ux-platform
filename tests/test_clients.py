from types import SimpleNamespace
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
