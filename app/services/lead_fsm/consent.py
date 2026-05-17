from __future__ import annotations


class LeadConsentEngine:
    YES = {"yes", "y", "ok", "sure", "please do", "continue", "go ahead"}
    NO = {"no", "n", "not now", "later", "stop", "no thanks"}

    def is_consent_granted(self, message: str) -> bool:
        return str(message or "").strip().lower() in self.YES

    def is_consent_denied(self, message: str) -> bool:
        return str(message or "").strip().lower() in self.NO

    def should_offer_cta(self, intent: str, confidence: float) -> bool:
        return intent in {"product_inquiry", "pricing"} and confidence >= 0.75
