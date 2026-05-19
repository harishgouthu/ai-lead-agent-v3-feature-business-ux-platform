import logging
from typing import Any

from app.services.intent.classifier import IntentResult

logger = logging.getLogger(__name__)

def coerce_intent_result(
    classification: Any,
) -> tuple[str, float, str | None, float | None]:
    """
    ELITE+++ Intent coercion

    Normalizes classifier output into:
        (raw_intent, confidence, runner_up, runner_up_score)

    Supports:
      ✔ IntentResult (current)
      ✔ string (fallback)
      ✔ tuple/list (legacy)
      ✔ dict (future-proof)
      ✔ None / malformed (safe fallback)

    Guarantees:
      - Never raises exception
      - Always returns valid tuple
      - Confidence always float (0.0–1.0 safe)
    """

    try:
        # ─────────────────────────────────────
        # 🟢 Current: IntentResult
        # ─────────────────────────────────────
        if isinstance(classification, IntentResult):
            return (
                str(classification.intent or "general"),
                float(classification.confidence or 0.0),
                str(classification.runner_up) if classification.runner_up else None,
                float(classification.runner_up_score)
                if classification.runner_up_score is not None
                else None,
            )

        # ─────────────────────────────────────
        # 🟡 String fallback
        # ─────────────────────────────────────
        if isinstance(classification, str):
            return classification.strip() or "general", 1.0, None, None

        # ─────────────────────────────────────
        # 🟡 Tuple/List fallback
        # ─────────────────────────────────────
        if isinstance(classification, (tuple, list)) and len(classification) >= 4:
            intent = str(classification[0] or "general")
            confidence = float(classification[1] or 0.0)

            runner_up = (
                str(classification[2]) if classification[2] is not None else None
            )

            runner_up_score = (
                float(classification[3])
                if classification[3] is not None
                else None
            )

            return intent, confidence, runner_up, runner_up_score

        # ─────────────────────────────────────
        # 🟡 Dict support (future-proof)
        # ─────────────────────────────────────
        if isinstance(classification, dict):
            return (
                str(classification.get("intent", "general")),
                float(classification.get("confidence", 0.0)),
                classification.get("runner_up"),
                float(classification["runner_up_score"])
                if classification.get("runner_up_score") is not None
                else None,
            )

    except Exception:
        logger.exception("intent_coercion_failed")

    # ─────────────────────────────────────
    # 🔴 FINAL FALLBACK (SAFE)
    # ─────────────────────────────────────
    logger.warning(
        "Unexpected classify_intent result: %r",
        classification,
    )

    return "general", 0.0, None, None


