from app.agents.orchestrator import filter_context_by_intent, should_enter_lead_flow
from app.db.models import LeadCaptureMode


def test_filter_context_by_intent_removes_lead_chunks_for_info():
    chunks = [
        "Our clinic provides aligners and implants.",
        "Please share your full name and phone number for callback.",
    ]

    filtered = filter_context_by_intent("INFO", chunks)

    assert filtered == ["Our clinic provides aligners and implants."]


def test_filter_context_by_intent_keeps_chunks_for_non_info():
    chunks = ["Please share your full name and phone number for callback."]

    filtered = filter_context_by_intent("LEAD", chunks)

    assert filtered == chunks


def test_should_enter_lead_flow_respects_mode_and_state():
    assert should_enter_lead_flow(LeadCaptureMode.disabled, "IDLE", "LEAD") is False
    assert should_enter_lead_flow(LeadCaptureMode.intent, "IDLE", "INFO") is False
    assert should_enter_lead_flow(LeadCaptureMode.intent, "IDLE", "LEAD") is True
    assert should_enter_lead_flow(LeadCaptureMode.always, "IDLE", "INFO") is True
    assert should_enter_lead_flow(LeadCaptureMode.intent, "COLLECTING_NAME", "INFO") is True
