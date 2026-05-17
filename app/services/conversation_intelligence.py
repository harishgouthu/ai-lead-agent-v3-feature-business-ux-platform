from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.db.models import LeadFSMState


@dataclass(slots=True)
class EmotionalSignal:
    primary: str
    frustration: bool = False
    hesitation: bool = False
    confusion: bool = False
    curiosity: bool = False
    urgency: bool = False
    resistance: bool = False


@dataclass(slots=True)
class TrustMetrics:
    trust_score: float
    engagement_score: float
    buying_readiness: float
    conversational_quality: float
    interaction_depth: int
    objection_level: float


class EmotionalIntelligenceEngine:
    FRUSTRATION_PATTERNS = (
        "stop asking", "you already asked", "why again", "don't ask", "dont ask", "annoying", "irritating",
    )
    HESITATION_PATTERNS = ("not sure", "maybe", "let me think", "later")
    CONFUSION_PATTERNS = ("confused", "didn't get", "did not get", "what do you mean", "can you explain")
    RESISTANCE_PATTERNS = ("no thanks", "not interested", "stop", "leave it")
    URGENCY_PATTERNS = ("urgent", "asap", "immediately", "today")

    def analyze(self, message: str) -> EmotionalSignal:
        text = str(message or "").strip().lower()
        frustration = any(p in text for p in self.FRUSTRATION_PATTERNS)
        hesitation = any(p in text for p in self.HESITATION_PATTERNS)
        confusion = any(p in text for p in self.CONFUSION_PATTERNS)
        resistance = any(p in text for p in self.RESISTANCE_PATTERNS)
        urgency = any(p in text for p in self.URGENCY_PATTERNS)
        curiosity = "?" in text and not (frustration or resistance)

        primary = "neutral"
        if frustration:
            primary = "frustration"
        elif resistance:
            primary = "resistance"
        elif confusion:
            primary = "confusion"
        elif hesitation:
            primary = "hesitation"
        elif urgency:
            primary = "urgency"
        elif curiosity:
            primary = "curiosity"

        return EmotionalSignal(
            primary=primary,
            frustration=frustration,
            hesitation=hesitation,
            confusion=confusion,
            curiosity=curiosity,
            urgency=urgency,
            resistance=resistance,
        )


class TrustEngine:
    def compute(self, *, lead_score: int, intent_history: list[str], emotion: EmotionalSignal, retrieved_chunks: int = 0) -> TrustMetrics:
        interaction_depth = len(intent_history)
        repeated_buying = sum(1 for i in intent_history[-4:] if i in {"pricing", "product_inquiry", "lead_capture"})
        engagement_score = min(100.0, (interaction_depth * 12.0) + (repeated_buying * 8.0))
        objection_level = 60.0 if emotion.frustration or emotion.resistance else 15.0 if emotion.hesitation else 5.0
        trust_score = max(0.0, min(100.0, 45.0 + (lead_score * 0.35) + (retrieved_chunks * 4.0) - (objection_level * 0.25)))
        buying_readiness = max(0.0, min(100.0, (lead_score * 0.7) + (repeated_buying * 8.0) - (objection_level * 0.2)))
        conversational_quality = max(0.0, min(100.0, 55.0 + (retrieved_chunks * 6.0) - (10.0 if emotion.confusion else 0.0)))
        return TrustMetrics(trust_score, engagement_score, buying_readiness, conversational_quality, interaction_depth, objection_level)


class ConversationStageEngine:
    def resolve(self, *, intent: str, context_data: dict[str, Any], lead_score: int, lead_fsm_state: LeadFSMState, emotion: EmotionalSignal, trust: TrustMetrics) -> str:
        if emotion.frustration or emotion.resistance:
            return "support"
        if lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
            return "lead_capture"
        if lead_fsm_state == LeadFSMState.captured:
            return "post_conversion"
        if context_data.get("awaiting_soft_cta_consent"):
            return "consent"
        if context_data.get("soft_cta_active"):
            return "soft_cta"
        if trust.buying_readiness >= 75 and intent in {"pricing", "product_inquiry", "services"}:
            return "buying_intent"
        if emotion.hesitation:
            return "hesitation"
        if intent == "support":
            return "support"
        if intent in {"general", "documents", "contact"}:
            return "discovery"
        if intent == "services":
            return "exploration"
        if intent in {"pricing", "product_inquiry"}:
            return "evaluation" if lead_score < 65 else "buying_intent"
        return "discovery"


class CTAEligibilityPolicy:
    def should_offer_soft_cta(self, *, threshold: int, lead_score: int, final_intent: str, fsm_state: LeadFSMState, is_greeting: bool, emotion: EmotionalSignal, context_data: dict[str, Any], trust: TrustMetrics) -> bool:
        if context_data.get("soft_cta_consent_granted"):
            return False
        if context_data.get("cta_cooldown_turns", 0) > 0:
            return False
        if emotion.frustration or emotion.resistance:
            return False
        if is_greeting or fsm_state != LeadFSMState.idle:
            return False
        if final_intent not in {"pricing", "product_inquiry", "services"}:
            return False
        return lead_score >= threshold and trust.trust_score >= 50
