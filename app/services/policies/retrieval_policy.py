from typing import Any

from app.db.models import LeadFSMState
from app.services.orchestration.helpers.retrieval import is_weak_retrieval


def should_use_retrieval_first_answer(
    intent: str,
    fsm_state: LeadFSMState,
    retrieved_chunks: list[Any],
    message: str | None = None,
) -> bool:
    """
    Production-grade retrieval-first gate.

    FIXES:
    ✔ prevents FSM bypass
    ✔ prevents lead-flow interruption
    ✔ prevents confirmation corruption
    ✔ multilingual-safe
    ✔ protects short confirmations
    ✔ protects lead escalation
    ✔ prevents weak retrieval shortcuts
    ✔ preserves conversational continuity
    """

    normalized_intent = str(
        intent or ""
    ).strip().lower()

    normalized_message = str(
        message or ""
    ).strip().lower()

    # ---------------------------------------------------------
    # NEVER BYPASS ACTIVE FSM
    # ---------------------------------------------------------

    if fsm_state in {

        LeadFSMState.collecting,
        LeadFSMState.confirming,
        LeadFSMState.captured,
    }:
        return False

    # ---------------------------------------------------------
    # NO RETRIEVAL DATA
    # ---------------------------------------------------------

    if not retrieved_chunks:
        return False

    # ---------------------------------------------------------
    # NEVER BYPASS FSM-CRITICAL INTENTS
    # ---------------------------------------------------------

    if normalized_intent in {

        "affirmative",
        "negative",
        "restart",
        "lead_capture",
    }:
        return False

    # ---------------------------------------------------------
    # SHORT CONFIRMATION GUARD
    # ---------------------------------------------------------

    FSM_CRITICAL_MESSAGES = {

        # English
        "yes",
        "no",
        "sure",
        "confirm",
        "cancel",

        # Telugu
        "అవును",
        "లేదు",
        "avunu",
        "ledu",

        # Hindi
        "haan",
        "nahi",
        "हाँ",
        "नहीं",

        # Tamil
        "ஆம்",
        "இல்லை",

        # Kannada
        "ಹೌದು",
        "ಇಲ್ಲ",
    }

    if normalized_message in FSM_CRITICAL_MESSAGES:
        return False

    # ---------------------------------------------------------
    # WEAK RETRIEVAL PROTECTION
    # ---------------------------------------------------------

    if is_weak_retrieval(
        retrieved_chunks,
        normalized_intent,
    ):
        return False

    # ---------------------------------------------------------
    # SAFE INTENTS FOR DIRECT RETRIEVAL
    # ---------------------------------------------------------

    SAFE_RETRIEVAL_INTENTS = {

        "general",
        "documents",
        "pricing",
        "services",
        "product_inquiry",
        "contact",
        "faq",
    }

    return normalized_intent in SAFE_RETRIEVAL_INTENTS
