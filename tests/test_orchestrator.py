import app.services.notification as notification


if not hasattr(notification, "notify_new_lead"):
    async def _notify_new_lead(client_id: str, lead_data: dict[str, str]) -> None:
        _ = (client_id, lead_data)

    notification.notify_new_lead = _notify_new_lead


from app.agents.orchestrator import (
    filter_context_by_intent,
    prioritize_info_context,
    should_enter_lead_flow,
)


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




def test_filter_context_by_intent_fails_open_when_all_chunks_look_like_lead():
    chunks = ["Please share your full name and phone number for callback."]

    filtered = filter_context_by_intent("INFO", chunks)

    assert filtered == chunks


def test_filter_context_by_intent_does_not_remove_service_chunk_with_word_lead():
    chunks = ["Service lead time is usually 24-48 hours for report delivery."]

    filtered = filter_context_by_intent("INFO", chunks)

    assert filtered == chunks


def test_should_enter_lead_flow_respects_mode_and_state():
    assert should_enter_lead_flow(LeadCaptureMode.disabled, "IDLE", "LEAD") is False
    assert should_enter_lead_flow(LeadCaptureMode.intent, "IDLE", "INFO") is False
    assert should_enter_lead_flow(LeadCaptureMode.intent, "IDLE", "LEAD") is True
    assert should_enter_lead_flow(LeadCaptureMode.always, "IDLE", "INFO") is True
    assert should_enter_lead_flow(LeadCaptureMode.intent, "COLLECTING", "INFO") is True



def test_prioritize_info_context_prefers_relevant_service_chunks():
    question = "I need details about your services"
    chunks = [
        "Our services include property buying, selling, and renting.",
        "Promotions are subject to campaign validity period.",
        "We support site visits and documentation guidance.",
    ]

    selected = prioritize_info_context(question, chunks, limit=2)

    assert len(selected) == 2
    assert "services include property buying" in selected[0].lower()


def test_prioritize_info_context_downranks_policy_disclaimer_chunks():
    question = "What services do you provide?"
    chunks = [
        "Legal and tax advice must be finalized with certified professionals.",
        "Our services include buying, selling, and renting.",
    ]

    selected = prioritize_info_context(question, chunks, limit=1)

    assert selected == ["Our services include buying, selling, and renting."]

