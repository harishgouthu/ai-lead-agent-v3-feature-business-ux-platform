from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.routers.auth import logout, logout_all
from app.schemas.auth import RefreshTokenRequest


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_logout_revokes_matching_refresh_token(monkeypatch):
    token_row = SimpleNamespace(
        revoked=False,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db = SimpleNamespace(
        execute=AsyncMock(return_value=_Result(token_row)),
        commit=AsyncMock(),
    )
    current_user = SimpleNamespace(id=7)

    response = await logout(
        RefreshTokenRequest(refresh_token="abc"),
        db=db,
        current_user=current_user,
    )

    assert response.status_code == 204
    assert token_row.revoked is True
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_logout_returns_unauthorized_for_unknown_token():
    db = SimpleNamespace(execute=AsyncMock(return_value=_Result(None)), commit=AsyncMock())
    current_user = SimpleNamespace(id=7)

    with pytest.raises(HTTPException) as exc:
        await logout(
            RefreshTokenRequest(refresh_token="abc"),
            db=db,
            current_user=current_user,
        )

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_logout_all_revokes_user_sessions():
    db = SimpleNamespace(execute=AsyncMock(), commit=AsyncMock())
    current_user = SimpleNamespace(id=7)

    response = await logout_all(db=db, current_user=current_user)

    assert response.status_code == 204
    db.execute.assert_awaited_once()
    db.commit.assert_awaited_once()
