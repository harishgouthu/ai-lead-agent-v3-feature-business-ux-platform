import pytest
from fastapi import HTTPException

from app.core.dependencies import validate_client_api_key
from app.core.security import create_chat_token, hash_api_key
from app.db.models import Client


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        class _Scalars:
            def __init__(self, value):
                self._value = value

            def all(self):
                return self._value

        return _Scalars(self._value)


class FakeDBSession:
    def __init__(self, value):
        self._value = value

    async def execute(self, _query):
        return _Result(self._value)


@pytest.mark.asyncio
async def test_validate_client_api_key_accepts_short_lived_chat_token():
    client = Client(id="tenant-1", name="Tenant", slug="tenant", api_key_hash=hash_api_key("master"))
    db = FakeDBSession(client)

    token = create_chat_token(client_id="tenant-1", session_external_id="web-user-1")
    resolved = await validate_client_api_key(db=db, client_id="tenant-1", x_chat_token=token)

    assert resolved.id == "tenant-1"


@pytest.mark.asyncio
async def test_validate_client_api_key_rejects_chat_token_for_wrong_tenant():
    client = Client(id="tenant-1", name="Tenant", slug="tenant", api_key_hash=hash_api_key("master"))
    db = FakeDBSession(client)

    token = create_chat_token(client_id="tenant-2", session_external_id="web-user-2")
    with pytest.raises(HTTPException) as exc:
        await validate_client_api_key(db=db, client_id="tenant-1", x_chat_token=token)

    assert exc.value.detail == "Invalid API key or chat token."


@pytest.mark.asyncio
async def test_validate_client_api_key_requires_client_id_path_param():
    client = Client(id="tenant-1", name="Tenant", slug="tenant", api_key_hash=hash_api_key("master"))
    db = FakeDBSession(client)

    with pytest.raises(HTTPException) as exc:
        await validate_client_api_key(db=db, client_id=None, x_api_key="master")

    assert exc.value.status_code == 400
    assert "client_id path parameter is required" in exc.value.detail
