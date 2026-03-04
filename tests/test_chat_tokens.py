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
    def __init__(self, value, expected_client_id: str | None = None):
        self._value = value
        self._expected_client_id = expected_client_id

    async def execute(self, query):
        params = query.compile().params
        query_client_id = params.get("id_1")

        if self._expected_client_id is not None and query_client_id != self._expected_client_id:
            return _Result(None)

        return _Result(self._value)


# =========================
# VALID TOKEN
# =========================

@pytest.mark.asyncio
async def test_validate_client_api_key_accepts_short_lived_chat_token():
    client = Client(
        id="tenant-1",
        name="Tenant",
        slug="tenant",
        api_key_hash=hash_api_key("master"),
    )
    db = FakeDBSession(client, expected_client_id="tenant-1")

    token = create_chat_token(
        client_id="tenant-1",
        session_external_id="web-user-1",
    )

    resolved = await validate_client_api_key(
        db=db,
        client_id="tenant-1",
        x_chat_token=token,
    )

    assert resolved.id == "tenant-1"


# =========================
# WRONG TENANT TOKEN
# =========================

@pytest.mark.asyncio
async def test_validate_client_api_key_rejects_chat_token_for_wrong_tenant():
    client = Client(
        id="tenant-1",
        name="Tenant",
        slug="tenant",
        api_key_hash=hash_api_key("master"),
    )
    db = FakeDBSession(client, expected_client_id="tenant-1")

    token = create_chat_token(
        client_id="tenant-2",
        session_external_id="web-user-2",
    )

    with pytest.raises(HTTPException) as exc:
        await validate_client_api_key(
            db=db,
            client_id="tenant-1",
            x_chat_token=token,
        )

    assert exc.value.status_code in (401, 403)


# =========================
# MISSING CLIENT ID
# =========================

@pytest.mark.asyncio
async def test_validate_client_api_key_requires_client_id_path_param():
    client = Client(
        id="tenant-1",
        name="Tenant",
        slug="tenant",
        api_key_hash=hash_api_key("master"),
    )
    db = FakeDBSession(client, expected_client_id="tenant-1")

    with pytest.raises(HTTPException) as exc:
        await validate_client_api_key(
            db=db,
            client_id=None,
            x_api_key="master",
        )

    assert exc.value.status_code == 404
