from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import re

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


class TopicMemoryEngine:
    FOLLOW_UP_TOKENS = {"those", "that", "it", "them", "there", "same", "nearby", "previous"}

    def update(self, *, context_data: dict[str, Any], message: str, intent: str, requirement_profile: dict[str, Any] | None = None) -> dict[str, Any]:
        memory = dict((context_data or {}).get("topic_memory") or {})
        clean_message = str(message or "").strip()
        requirement_profile = dict(requirement_profile or {})

        recent_topics = list(memory.get("recent_topics") or [])
        entities = dict(memory.get("entities") or {})
        graph = dict(memory.get("graph") or {})
        recommendations = list(memory.get("recommendations") or [])

        topic = self._infer_topic(intent=intent, requirement_profile=requirement_profile, message=clean_message)
        if topic:
            recent_topics.append(topic)
            recent_topics = recent_topics[-8:]
            if len(recent_topics) >= 2:
                prev = recent_topics[-2]
                if prev != topic:
                    edges = list(graph.get(prev) or [])
                    if topic not in edges:
                        edges.append(topic)
                    graph[prev] = edges[-6:]

        for key in ("location", "budget", "property_type", "bhk", "project"):
            value = requirement_profile.get(key)
            if value:
                entities[key] = value
        if clean_message and intent in {"pricing", "product_inquiry", "services"}:
            recommendations.append(clean_message)
            recommendations = recommendations[-5:]

        memory.update(
            {
                "recent_topics": recent_topics,
                "entities": entities,
                "graph": graph,
                "recommendations": recommendations,
                "active_topic": recent_topics[-1] if recent_topics else None,
            }
        )
        context_data["topic_memory"] = memory
        context_data["retrieval_topic_history"] = recent_topics[-4:]
        return context_data

    def build_retrieval_query(self, *, message: str, requirement: str | None, topic_memory: dict[str, Any] | None = None) -> str:
        clean_message = str(message or "").strip()
        requirement_text = str(requirement or "").strip()
        topic_memory = dict(topic_memory or {})
        history = list(topic_memory.get("recent_topics") or [])
        active_topic = str(topic_memory.get("active_topic") or "").strip()
        is_follow_up = len(clean_message.split()) <= 6 and any(t in clean_message.lower() for t in self.FOLLOW_UP_TOKENS)
        if is_follow_up:
            anchor = active_topic or (history[-1] if history else "")
            if anchor:
                clean_message = f"{anchor} {clean_message}".strip()
        if requirement_text and requirement_text.lower() not in clean_message.lower():
            clean_message = f"{requirement_text} {clean_message}".strip()
        return clean_message

    def _infer_topic(self, *, intent: str, requirement_profile: dict[str, Any], message: str) -> str:
        if requirement_profile.get("location"):
            return f"location:{requirement_profile['location']}"
        if requirement_profile.get("budget"):
            return f"budget:{requirement_profile['budget']}"
        if requirement_profile.get("property_type"):
            return f"property:{requirement_profile['property_type']}"
        if intent in {"pricing", "product_inquiry", "services"}:
            snippet = re.sub(r"\s+", " ", message).strip()
            return snippet[:80] if snippet else intent
        return intent


class ContextualCTAEngine:
    def compose(self, *, final_intent: str, context_data: dict[str, Any], emotion: EmotionalSignal, trust: TrustMetrics) -> str:
        entities = ((context_data or {}).get("topic_memory") or {}).get("entities") or {}
        location = entities.get("location")
        budget = entities.get("budget")
        if emotion.hesitation or emotion.confusion:
            return "If you'd like, I can simplify this and recommend the best options step-by-step."
        if final_intent == "pricing":
            if budget:
                return f"Would you like a detailed pricing comparison within your budget of {budget}?"
            return "Would you like a detailed pricing comparison based on your preferred range?"
        if final_intent in {"product_inquiry", "services"}:
            if location and budget:
                return f"I can also suggest nearby projects in {location} within your preferred budget of {budget}."
            if location:
                return f"I can also suggest high-fit projects near {location}. Would that help?"
        if trust.trust_score >= 65:
            return "Would you like an advisor to guide you personally with the best-matching options?"
        return "Would you like me to shortlist the best options for you?"
