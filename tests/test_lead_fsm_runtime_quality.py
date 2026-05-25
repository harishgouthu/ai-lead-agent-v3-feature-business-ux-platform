from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

import pytest

from app.db.models import ChannelEnum, LeadCaptureMode, LeadFSMState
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


@pytest.mark.asyncio
async def test_stale_pause_flag_does_not_skip_active_phone_capture(monkeypatch):
    called = False

    async def fake_handle_lead_fsm(**kwargs):
        nonlocal called
        called = True
        session = kwargs["session"]
        context = dict(session.context_data)
        lead_data = dict(context.get("lead_data") or {})
        lead_data["name"] = "Hareesh"
        lead_data["phone"] = "9912897433"
        context["lead_data"] = lead_data
        context["next_field"] = None
        context["retry_count"] = 0
        context.pop("validation_error", None)
        session.context_data = context
        session.lead_fsm_state = LeadFSMState.collecting
        return LeadFSMState.collecting, context

    monkeypatch.setattr(orchestrator, "_handle_lead_fsm", fake_handle_lead_fsm)

    session = _session()
    session.lead_fsm_state = LeadFSMState.collecting
    session.context_data = {
        "lead_data": {"name": "Hareesh"},
        "next_field": "phone",
        "retry_count": 1,
        "validation_error": "invalid_phone",
        "fsm_paused": True,
        "fsm_paused_state": "collecting",
        "fsm_paused_next_field": "phone",
        "fsm_paused_lead_data": {"name": "Hareesh"},
        "fsm_paused_at": datetime.now(timezone.utc).isoformat(),
    }
    state = orchestrator.OrchestrationState.from_session(session)

    result = await orchestrator._run_fsm_stage(
        DummyDB(),
        state=state,
        client=_client(),
        client_id="client-1",
        session_id="session-1",
        clean_message="9912897433",
        final_intent="contact",
        intent_confidence=0.95,
        is_noise_guard=False,
        previous_fsm_state=LeadFSMState.collecting,
    )

    assert called is True
    assert result.fsm_paused_for_retrieval is False
    assert state.context_data["lead_data"]["phone"] == "9912897433"
    assert state.context_data["retry_count"] == 0
    assert "validation_error" not in state.context_data
    assert state.context_data.get("fsm_paused") is False
    assert "fsm_paused_state" not in state.context_data


def test_requirement_merge_deduplicates_and_preserves_refinements():
    merged = runtime._merge_requirement("Need apartment", "2BHK near Hitech City")
    merged = runtime._merge_requirement(merged, "Budget 40k")
    merged = runtime._merge_requirement(merged, "Budget 40k")

    assert merged == "Need apartment | 2BHK near Hitech City | Budget 40k"


def test_pause_expiry_handles_stale_and_legacy_pauses():
    assert orchestrator._is_fsm_pause_expired({"fsm_paused": True}, 30) is True

    paused_at = (datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat()
    assert orchestrator._is_fsm_pause_expired({"fsm_paused_at": paused_at}, 30) is True


def test_platform_message_id_controls_request_fingerprint():
    first = orchestrator._stable_request_fingerprint(
        client_id="client-1",
        session_external_id="chat-1",
        channel=ChannelEnum.telegram,
        clean_message="9912897433",
        platform_message_id="42",
    )
    replay = orchestrator._stable_request_fingerprint(
        client_id="client-1",
        session_external_id="chat-1",
        channel=ChannelEnum.telegram,
        clean_message="edited text should not matter",
        platform_message_id="42",
    )
    next_message = orchestrator._stable_request_fingerprint(
        client_id="client-1",
        session_external_id="chat-1",
        channel=ChannelEnum.telegram,
        clean_message="9912897433",
        platform_message_id="43",
    )

    assert first == replay
    assert first != next_message


def test_append_once_prevents_duplicate_cta_text():
    text = "Here are the options.\n\nWould you like our team to contact you with the best options?"
    result = orchestrator._append_once(
        text,
        "Would you like our team to contact you with the best options?",
    )

    assert result == text
