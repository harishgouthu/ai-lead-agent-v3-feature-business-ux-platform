from app.services.control_router import route_control_message
from app.services.intent import semantic_classify_intent
from app.services.lead_fsm.policies import YES_CONFIRMATIONS, NO_CONFIRMATIONS
from app.services.response_validation import validate_response

import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize("message,lang", [
    ("తెలుగులో చెప్పండి", "te"),
    ("हिंदी में बताओ", "hi"),
    ("தமிழில் சொல்லுங்கள்", "ta"),
    ("ಕನ್ನಡದಲ್ಲಿ ಹೇಳಿ", "kn"),
    ("മലയാളത്തിൽ പറയൂ", "ml"),
    ("বাংলায় বলুন", "bn"),
])
async def test_language_switch_native_script(message, lang):
    decision = route_control_message(message)
    assert decision.action == "language_switch"
    assert decision.language == lang


@pytest.mark.asyncio
@pytest.mark.parametrize("message,expected", [
    ("నాకు కాల్ చేయండి", "lead_capture"),
    ("मुझे कॉल करें", "lead_capture"),
    ("demo venum", "lead_capture"),
    ("ಬೆಲೆ ಎಷ್ಟು", "pricing"),
    ("phone number కావాలి", "contact"),
])
async def test_intent_keyword_recovery_multilingual(message, expected):
    result = await semantic_classify_intent(message)
    assert result.intent == expected


def test_multilingual_yes_no_confirmations_expanded():
    assert "అవును" in YES_CONFIRMATIONS
    assert "हाँ" in YES_CONFIRMATIONS
    assert "ஆம்" in YES_CONFIRMATIONS
    assert "ಕాదు" in NO_CONFIRMATIONS
    assert "नहीं" in NO_CONFIRMATIONS


def test_response_validation_blocks_language_drift_and_unsafe_claims():
    chunks = [{"text": "Pricing starts at 10,000 INR per month."}]
    drift = validate_response(candidate_text="ధర 10000", user_language="en", retrieved_chunks=chunks, empty_result_fallback="fallback")
    assert drift.blocked_reason == "language_drift"

    unsafe = validate_response(candidate_text="Acme corp guarantees 100% returns", user_language="en", retrieved_chunks=chunks, empty_result_fallback="fallback")
    assert unsafe.blocked_reason == "hallucinated_entity"


def test_response_validation_grounding_tiers():
    chunks = [{"text": "Contact support at +91-9000000000 for callback booking."}]
    result = validate_response(candidate_text="Contact support at +91-9000000000 for callback booking", user_language="en", retrieved_chunks=chunks, empty_result_fallback="fallback")
    assert result.confidence_tier in {"trusted", "warning"}

@pytest.mark.asyncio
@pytest.mark.parametrize("message,expected", [
    ("అవును", "affirmative"),
    ("हाँ", "affirmative"),
    ("ஆம்", "affirmative"),
    ("ಹೌದು", "affirmative"),
    ("లేదు", "negative"),
    ("नहीं", "negative"),
    ("இல்லை", "negative"),
    ("ഇല്ല", "negative"),
    ("restart", "restart"),
    ("మళ్లీ మొదలు", "restart"),
    ("malli modalu", "restart"),
    ("dobara", "restart"),
])
async def test_multilingual_confirmation_and_restart_intents(message, expected):
    result = await semantic_classify_intent(message)
    assert result.intent == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("message,expected", [
    ("please ನನಗೆ ಕರೆ ಮಾಡಿ", "lead_capture"),
    ("నాకు కాల్ చేయండి", "lead_capture"),
    ("मुझे कॉल करें", "lead_capture"),
    ("ನನಗೆ ಕರೆ ಮಾಡಿ", "lead_capture"),
    ("phone number కావాలి", "contact"),
    ("ఫోన్ నంబర్ ఇవ్వండి", "contact"),
    ("संपर्क विवरण भेजें", "contact"),
    ("தொடர்பு எண் வேண்டும்", "contact"),
    ("price enti", "pricing"),
    ("ధర ఎంత", "pricing"),
    ("कीमत बताओ", "pricing"),
    ("ಬೆಲೆ ಎಷ್ಟು", "pricing"),
])
async def test_multilingual_deterministic_keyword_routing(message, expected):
    result = await semantic_classify_intent(message)
    assert result.intent == expected
