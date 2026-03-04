from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.db.models import MessageRole, RoleEnum
from app.routers.sessions import (
    list_session_intent_decisions,
    list_session_lead_flow,
    list_session_messages,
)


class _Result:
    def __init__(self, scalar=None, rows=None):
        self._scalar = scalar
        self._rows = rows or []

    def scalar_one_or_none(self):
        return self._scalar

    def scalar_one(self):
        return self._scalar

    def scalars(self):
        return self

    def all(self):
        return self._rows


@pytest.mark.asyncio
async def test_list_session_messages_returns_rows_for_owner():
    session = SimpleNamespace(id="s1", client_id="tenant-1")
    rows = [
        SimpleNamespace(
            id=1,
            session_id="s1",
            role=MessageRole.user,
            content="hello",
            tokens_used=5,
            created_at=datetime.now(),
        )
    ]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=session), _Result(scalar=1), _Result(rows=rows)]))
    user = SimpleNamespace(role=RoleEnum.owner, client_id="tenant-1")

    out = await list_session_messages("s1", skip=0, limit=50, db=db, user=user)

    assert out.total == 1
    assert out.items[0].content == "hello"


@pytest.mark.asyncio
async def test_list_session_messages_blocks_cross_tenant_access():
    session = SimpleNamespace(id="s1", client_id="tenant-1")
    db = SimpleNamespace(execute=AsyncMock(return_value=_Result(scalar=session)))
    user = SimpleNamespace(role=RoleEnum.owner, client_id="tenant-2")

    with pytest.raises(HTTPException) as exc:
        await list_session_messages("s1", db=db, user=user)

    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_list_intent_decisions_returns_rows():
    session = SimpleNamespace(id="s1", client_id="tenant-1")
    rows = [
        SimpleNamespace(
            id=1,
            session_id="s1",
            message_id=1,
            client_id="tenant-1",
            raw_message="hi",
            intent="INFO",
            confidence=0.9,
            runner_up="LEAD",
            runner_up_score=0.1,
            fsm_state_before="IDLE",
            fsm_state_after="IDLE",
            classifier_ms=10,
            created_at=datetime.now(),
        )
    ]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=session), _Result(scalar=1), _Result(rows=rows)]))
    user = SimpleNamespace(role=RoleEnum.admin, client_id=None)

    out = await list_session_intent_decisions("s1", skip=0, limit=50, db=db, user=user)

    assert out.total == 1
    assert out.items[0].intent == "INFO"


@pytest.mark.asyncio
async def test_list_session_lead_flow_redacts_field_value_for_owner():
    session = SimpleNamespace(id="s1", client_id="tenant-1")
    rows = [
        SimpleNamespace(
            id=10,
            session_id="s1",
            client_id="tenant-1",
            lead_id=5,
            event_type="field_collected",
            from_state="COLLECTING",
            to_state="COLLECTING",
            field_name="phone",
            field_value="+1234567890",
            payload={},
            created_at=datetime.now(),
        )
    ]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=session), _Result(scalar=1), _Result(rows=rows)]))
    user = SimpleNamespace(role=RoleEnum.owner, client_id="tenant-1")

    out = await list_session_lead_flow("s1", skip=0, limit=50, db=db, user=user)

    assert out.total == 1
    assert out.items[0].field_value is None


@pytest.mark.asyncio
async def test_list_session_lead_flow_keeps_field_value_for_admin():
    session = SimpleNamespace(id="s1", client_id="tenant-1")
    rows = [
        SimpleNamespace(
            id=10,
            session_id="s1",
            client_id="tenant-1",
            lead_id=5,
            event_type="field_collected",
            from_state="COLLECTING",
            to_state="COLLECTING",
            field_name="phone",
            field_value="****7890",
            payload={},
            created_at=datetime.now(),
        )
    ]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=session), _Result(scalar=1), _Result(rows=rows)]))
    user = SimpleNamespace(role=RoleEnum.admin, client_id=None)

    out = await list_session_lead_flow("s1", skip=0, limit=50, db=db, user=user)

    assert out.total == 1
    assert out.items[0].field_value == "****7890"
