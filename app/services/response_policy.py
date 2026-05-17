from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(slots=True)
class ResponsePolicyDecision:
    mode: str
    allow_cta: bool
    use_retrieval_only: bool
    fallback_required: bool
    allow_generation: bool
    requires_grounding_validation: bool
    block_hallucination_risk: bool
    safe_response_reason: str | None = None


class ResponsePolicyEngine:
    """
    Production-grade response governance engine.

    Responsibilities:
    - Prevent hallucinated responses
    - Govern retrieval-only behavior
    - Control CTA eligibility
    - Enforce fallback safety
    - Protect against weak grounding
    - Route generation policy safely
    """

    HIGH_RISK_INTENTS = {
        "pricing",
        "contact",
        "company_info",
        "legal",
        "medical",
        "financial",
    }

    MIN_RETRIEVAL_CONFIDENCE = 0.45

    STRONG_RETRIEVAL_CONFIDENCE = 0.72

    def decide(
        self,
        *,
        retrieval_confidence: float,
        cta_eligible: bool,
        intent: str = "general",
        retrieved_chunks: Iterable[str] | None = None,
        short_answer: bool = False,
        frustration_detected: bool = False,
    ) -> ResponsePolicyDecision:

        normalized_intent = (
            str(intent or "general")
            .strip()
            .lower()
        )

        chunks = list(retrieved_chunks or [])

        weak_retrieval = (
            retrieval_confidence
            < self.MIN_RETRIEVAL_CONFIDENCE
        )

        strong_retrieval = (
            retrieval_confidence
            >= self.STRONG_RETRIEVAL_CONFIDENCE
        )

        has_chunks = bool(chunks)

        mode = (
            "short"
            if short_answer
            else "standard"
        )

        # --------------------------------------------------
        # HIGH-RISK HALLUCINATION PROTECTION
        # --------------------------------------------------

        if (
            normalized_intent
            in self.HIGH_RISK_INTENTS
            and (
                weak_retrieval
                or not has_chunks
            )
        ):

            return ResponsePolicyDecision(
                mode=mode,
                allow_cta=False,
                use_retrieval_only=True,
                fallback_required=True,
                allow_generation=False,
                requires_grounding_validation=True,
                block_hallucination_risk=True,
                safe_response_reason=(
                    "weak_grounding_high_risk_intent"
                ),
            )

        # --------------------------------------------------
        # WEAK RETRIEVAL SAFETY
        # --------------------------------------------------

        if weak_retrieval:

            return ResponsePolicyDecision(
                mode=mode,
                allow_cta=False,
                use_retrieval_only=True,
                fallback_required=True,
                allow_generation=False,
                requires_grounding_validation=True,
                block_hallucination_risk=True,
                safe_response_reason=(
                    "weak_retrieval"
                ),
            )

        # --------------------------------------------------
        # FRUSTRATION SAFETY
        # --------------------------------------------------

        if frustration_detected:

            return ResponsePolicyDecision(
                mode="empathetic_short",
                allow_cta=False,
                use_retrieval_only=False,
                fallback_required=False,
                allow_generation=True,
                requires_grounding_validation=True,
                block_hallucination_risk=False,
                safe_response_reason=(
                    "frustration_detected"
                ),
            )

        # --------------------------------------------------
        # STRONG RETRIEVAL
        # --------------------------------------------------

        if strong_retrieval:

            return ResponsePolicyDecision(
                mode=mode,
                allow_cta=cta_eligible,
                use_retrieval_only=False,
                fallback_required=False,
                allow_generation=True,
                requires_grounding_validation=True,
                block_hallucination_risk=False,
                safe_response_reason=None,
            )

        # --------------------------------------------------
        # MODERATE RETRIEVAL
        # --------------------------------------------------

        return ResponsePolicyDecision(
            mode=mode,
            allow_cta=False,
            use_retrieval_only=True,
            fallback_required=False,
            allow_generation=True,
            requires_grounding_validation=True,
            block_hallucination_risk=False,
            safe_response_reason=(
                "moderate_grounding"
            ),
        )