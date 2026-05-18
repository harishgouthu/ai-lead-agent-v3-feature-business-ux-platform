from __future__ import annotations

import logging
import re

from app.services.language_intelligence import (
    LanguageIntelligenceEngine,
)

logger = logging.getLogger(__name__)

language_engine = (
    LanguageIntelligenceEngine()
)


def detect_script_style(
    text: str,
) -> str:

    sample = str(text or "")

    if re.search(
        r"[ఀ-౿஀-௿ऀ-ॿಀ-೿]",
        sample,
    ):
        return "native"

    return "roman"


def detect_user_language(
    message: str,
    existing_language: str | None = None,
) -> str:

    msg = str(message or "").strip()

    if not msg:
        return existing_language or "en"

    try:

        result = (
            language_engine.detect_route(
                text=msg,
                fallback_language="en",
                existing_language=existing_language,
            )
        )

        detected_language = (
            result.get("language")
            or existing_language
            or "en"
        )

        detected_script = (
            result.get("script")
            or detect_script_style(msg)
        )

        logger.info(
            "language_detected",
            extra={
                "user_message": msg[:80],
                "detected_language": detected_language,
                "existing_language": existing_language,
                "script_type": detected_script,
            },
        )

        return str(detected_language)

    except Exception:

        logger.exception(
            "language_detection_failed",
            extra={
                "user_message": msg[:80],
                "existing_language": existing_language,
            },
        )

        return existing_language or "en"