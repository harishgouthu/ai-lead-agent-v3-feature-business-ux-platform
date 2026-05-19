from app.services.lead_fsm import LeadInterruptionEngine
from app.services.lead_fsm.policies import YES_CONFIRMATIONS, NO_CONFIRMATIONS


def is_soft_cta_consent_message(message: str) -> bool:
    msg = str(message or "").strip().lower()
    return msg in YES_CONFIRMATIONS or msg in NO_CONFIRMATIONS

def is_greeting_only(message: str) -> bool:
    val = str(message or "").strip().lower()
    return val in {"hi", "hello", "hey", "good morning", "good evening", "/start", "hola"}


def is_fsm_interrupting_question(intent: str, message: str) -> bool:
    return LeadInterruptionEngine().is_interrupting_question(intent, message)


def is_frustration_signal(message: str) -> bool:
    msg = str(message or "").strip().lower()
    if not msg:
        return False
    frustration_patterns = [
        "stop asking",
        "you already asked",
        "why again",
        "don't ask",
        "dont ask",
        "annoying",
        "irritating",
    ]
    return any(p in msg for p in frustration_patterns)
