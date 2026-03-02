from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.db.models import RoleEnum
from app.routers.documents import list_document_chunks
from app.routers.sessions import list_session_intent_decisions, list_session_messages


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def scalar_one(self):
        return len(self._rows)

    def scalars(self):
        return self

    def all(self):
        return self._rows


@pytest.mark.asyncio
async def test_list_session_messages_returns_rows_for_authorized_owner():
    session = SimpleNamespace(id='s-1', client_id='c-1')
    message = SimpleNamespace(
        id=1,
        session_id='s-1',
        role='user',
        content='hello',
        tokens_used=0,
        created_at='2024-01-01T00:00:00',
    )
    db = SimpleNamespace(execute=AsyncMock(side_effect=[_ScalarResult(session), _Rows([message]), _Rows([message])]))
    user = SimpleNamespace(role=RoleEnum.owner, client_id='c-1')

    out = await list_session_messages(session_id='s-1', skip=0, limit=50, db=db, user=user)

    assert out.total == 1
    assert out.items[0].content == 'hello'


@pytest.mark.asyncio
async def test_list_session_intent_decisions_denies_cross_client_owner():
    session = SimpleNamespace(id='s-1', client_id='c-2')
    db = SimpleNamespace(execute=AsyncMock(return_value=_ScalarResult(session)))
    user = SimpleNamespace(role=RoleEnum.owner, client_id='c-1')

    with pytest.raises(HTTPException) as exc:
        await list_session_intent_decisions(session_id='s-1', skip=0, limit=50, db=db, user=user)

    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_list_document_chunks_returns_chunks_for_admin():
    doc = SimpleNamespace(id=10, client_id='c-1', deleted_at=None)
    chunk = SimpleNamespace(
        id=5,
        document_id=10,
        client_id='c-1',
        chunk_index=0,
        content_type='faq',
        section_title=None,
        page_number=None,
        language='en',
        token_count=12,
        created_at='2024-01-01T00:00:00',
        deleted_at=None,
    )
    db = SimpleNamespace(execute=AsyncMock(side_effect=[_ScalarResult(doc), _Rows([chunk]), _Rows([chunk])]))
    user = SimpleNamespace(role=RoleEnum.admin, client_id=None)

    out = await list_document_chunks(document_id=10, skip=0, limit=50, db=db, user=user)

    assert out.total == 1
    assert out.items[0].chunk_index == 0


@pytest.mark.asyncio
async def test_list_document_chunks_denies_viewer():
    doc = SimpleNamespace(id=10, client_id='c-1', deleted_at=None)
    db = SimpleNamespace(execute=AsyncMock(return_value=_ScalarResult(doc)))
    user = SimpleNamespace(role=RoleEnum.viewer, client_id='c-1')

    with pytest.raises(HTTPException) as exc:
        await list_document_chunks(document_id=10, skip=0, limit=50, db=db, user=user)

    assert exc.value.status_code == 403
