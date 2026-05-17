from __future__ import annotations

from app.services.lead_fsm.policies import (
    EXPLICIT_LEAD_PHRASES,
    GREETING_MESSAGES,
    INFORMATIONAL_INTENTS,
    LEAD_START_INTENTS,
    SHORT_MESSAGE_GUARD_WORDS,
)


class LeadFlowDecisionEngine:
    def is_pure_greeting_only(self, message: str) -> bool:
        return str(message or "").strip().lower() in GREETING_MESSAGES

    def should_start_lead_flow(
        self,
        *,
        message: str,
        intent: str,
        intent_confidence: float,
        is_low_intent: bool,
        skip_llm_trigger: bool,
        consent_granted: bool,
        llm_decision: bool = False,
    ) -> bool:
        text = str(message or "").strip().lower()
        if is_low_intent or skip_llm_trigger:
            return False
        if intent == "lead_capture":
            return True
        if intent == "contact":
            return False
        if len(text.split()) <= SHORT_MESSAGE_GUARD_WORDS and intent not in LEAD_START_INTENTS:
            return False
        if intent == "product_inquiry" and intent_confidence >= 0.90 and len(text.split()) >= 4:
            return consent_granted
        if any(phrase in text for phrase in EXPLICIT_LEAD_PHRASES):
            return True
        if intent in INFORMATIONAL_INTENTS and intent_confidence < 0.75:
            return False
        return llm_decision and (intent == "lead_capture" or consent_granted)

    def classify_trigger_source(self, *, message: str, intent: str, llm_used: bool, started: bool) -> str:
        text = str(message or "").strip().lower()
        if intent == "lead_capture":
            return "intent"
        if intent == "contact":
            return "contact_info_intent"
        if any(phrase in text for phrase in EXPLICIT_LEAD_PHRASES):
            return "explicit_phrase"
        if llm_used:
            return "llm" if started else "llm_consent_gated"
        return "rule_engine"

    def should_escalate(self, *, message: str) -> bool:
        text = str(message or "").lower()
        return any(p in text for p in EXPLICIT_LEAD_PHRASES)

    def should_block(self, *, intent: str, message: str) -> bool:
        text = str(message or "").strip().lower()
        return intent in INFORMATIONAL_INTENTS and len(text.split()) <= SHORT_MESSAGE_GUARD_WORDS

    def should_require_consent(self, *, intent: str) -> bool:
        return intent != "lead_capture"
