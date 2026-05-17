from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class ResponsePolicyDecision:
    mode: str
    allow_cta: bool
    use_retrieval_only: bool
    fallback_required: bool


class ResponsePolicyEngine:
    def decide(self, *, retrieval_confidence: float, cta_eligible: bool, short_answer: bool = False) -> ResponsePolicyDecision:
        weak = retrieval_confidence < 0.45
        mode = "short" if short_answer else "standard"
        if weak:
            return ResponsePolicyDecision(mode=mode, allow_cta=False, use_retrieval_only=True, fallback_required=True)
        return ResponsePolicyDecision(mode=mode, allow_cta=cta_eligible, use_retrieval_only=True, fallback_required=False)
