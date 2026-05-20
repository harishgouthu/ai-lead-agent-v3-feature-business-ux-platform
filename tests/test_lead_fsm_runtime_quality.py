from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

import pytest

from app.db.models import LeadCaptureMode, LeadFSMState
from app.services.fsm import FSMTransitionRequest
from app.services.lead_fsm import runtime
from app.services import orchestrator


class DummyDB:
    async def flush(self):
        return None


async def _fake_transition_fsm(db, request: FSMTransitionRequest):
    request.session.lead_fsm_state = request.to_state
    return request.to_state, None


def _client():
    return SimpleNamespace(
        lead_capture_mode=LeadCaptureMode.intent,
        required_lead_fields=["name", "phone"],
    )


def _session():
    return SimpleNamespace(
        id=1,
        client_id="client-1",
        lead_fsm_state=LeadFSMState.idle,
        context_data={},
    )


@pytest.mark.asyncio
async def test_start_flow_extracts_name_from_same_message(monkeypatch):
    monkeypatch.setattr(runtime, "transition_fsm", _fake_transition_fsm)

    state, context = await runtime._handle_lead_fsm(
        db=DummyDB(),
        session=_session(),
        message="my name is hareesh",
        intent="general",
        intent_confidence=0.4,
        client=_client(),
        skip_llm_trigger=True,
    )

    assert state == LeadFSMState.collecting
    assert context["lead_data"]["name"] == "Hareesh"
    assert context["next_field"] == "phone"


@pytest.mark.asyncio
async def test_explicit_callback_extracts_name_before_prompt(monkeypatch):
    monkeypatch.setattr(runtime, "transition_fsm", _fake_transition_fsm)

    state, context = await runtime._handle_lead_fsm(
        db=DummyDB(),
        session=_session(),
        message="call me hareesh",
        intent="lead_capture",
        intent_confidence=0.97,
        client=_client(),
    )

    assert state == LeadFSMState.collecting
    assert context["lead_data"]["name"] == "Hareesh"
    assert context["next_field"] == "phone"


def test_requirement_merge_deduplicates_and_preserves_refinements():
    merged = runtime._merge_requirement("Need apartment", "2BHK near Hitech City")
    merged = runtime._merge_requirement(merged, "Budget 40k")
    merged = runtime._merge_requirement(merged, "Budget 40k")

    assert merged == "Need apartment | 2BHK near Hitech City | Budget 40k"


def test_pause_expiry_handles_stale_and_legacy_pauses():
    assert orchestrator._is_fsm_pause_expired({"fsm_paused": True}, 30) is True

    paused_at = (datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat()
    assert orchestrator._is_fsm_pause_expired({"fsm_paused_at": paused_at}, 30) is True


def test_append_once_prevents_duplicate_cta_text():
    text = "Here are the options.\n\nWould you like our team to contact you with the best options?"
    result = orchestrator._append_once(
        text,
        "Would you like our team to contact you with the best options?",
    )

    assert result == text
