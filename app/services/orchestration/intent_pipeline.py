from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.services.intent.classifier import (
    semantic_classify_intent,
)


@dataclass(slots=True)
class IntentPipelineResult:

    final_intent: str

    intent_confidence: float

    context_data: dict[str, Any]

    is_noise_guard: bool

    lead_score: int


class IntentPipeline:

    async def run(
        self,
        **kwargs,
    ) -> IntentPipelineResult:

        context_data = dict(
            kwargs.get(
                "context_data",
                {},
            )
        )

        clean_message = str(
            kwargs.get(
                "clean_message",
                "",
            )
        )

        control_decision = kwargs.get(
            "control_decision",
        )

        normalize_intent = kwargs.get(
            "normalize_intent",
        )

        apply_intent_correction = kwargs.get(
            "apply_intent_correction",
        )

        clean_message_lower = (
            clean_message.lower().strip()
        )

        is_noise_guard = (
            len(clean_message.split()) <= 1
            or clean_message_lower in {
                "hi",
                "ok",
                "yes",
                "thanks",
                "thank you",
            }
        )

        final_intent = "general"

        intent_confidence = 0.0

        semantic_result = None

        control_intent_map = {
            "restart": "restart",
            "language_switch": "general",
        }

        if (
            control_decision
            and control_decision.action
            in control_intent_map
        ):

            final_intent = (
                control_intent_map[
                    control_decision.action
                ]
            )

            intent_confidence = 1.0

        else:

            semantic_result = (
                await semantic_classify_intent(
                    clean_message
                )
            )

            raw_intent = str(
                semantic_result.intent
                or "general"
            )

            intent_confidence = float(
                semantic_result.confidence
                or 0.0
            )

            if callable(
                normalize_intent
            ):
                raw_intent = (
                    normalize_intent(
                        raw_intent
                    )
                )

            if callable(
                apply_intent_correction
            ):
                raw_intent = (
                    apply_intent_correction(
                        raw_intent,
                        clean_message,
                    )
                )

            final_intent = str(
                raw_intent
                or "general"
            )

            if semantic_result:

                context_data[
                    "intent_scores"
                ] = (
                    semantic_result.similarity_scores
                )

        lead_score = 0

        return IntentPipelineResult(
            final_intent=final_intent,
            intent_confidence=intent_confidence,
            context_data=context_data,
            is_noise_guard=is_noise_guard,
            lead_score=lead_score,
        )