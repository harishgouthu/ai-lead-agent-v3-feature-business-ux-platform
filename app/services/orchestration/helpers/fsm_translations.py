# =========================================================
# FSM MULTILINGUAL TRANSLATIONS
# Production-Grade Indian Multilingual FSM
#
# Supported Languages:
# - English (en)
# - Telugu (te)
# - Hindi (hi)
# - Tamil (ta)
# - Kannada (kn)
# - Malayalam (ml)
# - Bengali (bn)
# - Marathi (mr)
# - Gujarati (gu)
# - Punjabi (pa)
# =========================================================
import re

from app.services.orchestration.helpers.fsm_keys import FSM_TRANSLATIONS

# =========================================================
# SUPPORTED LANGUAGES
# =========================================================

SUPPORTED_LANGUAGES = {
    "en",
    "te",
    "hi",
    "ta",
    "kn",
    "ml",
    "bn",
    "mr",
    "gu",
    "pa",
}


# =========================================================
# DEFAULT LANGUAGE
# =========================================================

DEFAULT_LANGUAGE = "en"


# =========================================================
# FSM TRANSLATION HELPER
# =========================================================

import logging
from typing import Final


logger = logging.getLogger(__name__)


# =========================================================
# LANGUAGE ALIASES
# =========================================================

LANGUAGE_ALIASES: Final[dict[str, str]] = {

    # English
    "english": "en",
    "en-us": "en",
    "en-in": "en",

    # Telugu
    "telugu": "te",
    "te-in": "te",
    "tel": "te",

    # Hindi
    "hindi": "hi",
    "hi-in": "hi",

    # Tamil
    "tamil": "ta",
    "ta-in": "ta",

    # Kannada
    "kannada": "kn",
    "kn-in": "kn",

    # Malayalam
    "malayalam": "ml",
    "ml-in": "ml",

    # Bengali
    "bengali": "bn",
    "bangla": "bn",
    "bn-in": "bn",

    # Marathi
    "marathi": "mr",
    "mr-in": "mr",

    # Gujarati
    "gujarati": "gu",
    "gu-in": "gu",

    # Punjabi
    "punjabi": "pa",
    "pa-in": "pa",
}


# =========================================================
# FSM TRANSLATION HELPER
# Production-grade:
# - safe fallback handling
# - alias normalization
# - logging
# - runtime protection
# =========================================================

def _fsm_text(
    key: str,
    language: str = DEFAULT_LANGUAGE,
) -> str:

    # -----------------------------------------------------
    # Normalize incoming language
    # -----------------------------------------------------

    normalized_language = (
        str(language or DEFAULT_LANGUAGE)
        .strip()
        .lower()
    )

    logger.info(
        "FSM_TRANSLATION_START",
        extra={
            "key": key,
            "incoming_language": language,
            "normalized_language": normalized_language,
        },
    )

    # -----------------------------------------------------
    # Resolve aliases
    # -----------------------------------------------------

    normalized_language = LANGUAGE_ALIASES.get(
        normalized_language,
        normalized_language,
    )

    logger.info(
        "FSM_TRANSLATION_ALIAS",
        extra={
            "key": key,
            "resolved_language": normalized_language,
        },
    )

    # -----------------------------------------------------
    # Fallback unsupported languages
    # -----------------------------------------------------

    if normalized_language not in SUPPORTED_LANGUAGES:

        logger.warning(
            "Unsupported FSM language '%s'. "
            "Falling back to '%s'.",
            normalized_language,
            DEFAULT_LANGUAGE,
        )

        normalized_language = DEFAULT_LANGUAGE

    # -----------------------------------------------------
    # Get translation bucket safely
    # -----------------------------------------------------

    translations = FSM_TRANSLATIONS.get(key)

    # -----------------------------------------------------
    # Missing translation key protection
    # -----------------------------------------------------

    if not isinstance(translations, dict):

        logger.warning(
            "Missing FSM translation key: %s",
            key,
        )

        fallback_bucket = FSM_TRANSLATIONS.get(
            "fallback",
            {},
        )

        result = str(
            fallback_bucket.get(
                normalized_language,
                fallback_bucket.get(
                    DEFAULT_LANGUAGE,
                    "",
                ),
            )
        )

        logger.info(
            "FSM_TRANSLATION_FALLBACK_KEY",
            extra={
                "key": key,
                "language": normalized_language,
                "result": result[:100],
            },
        )

        return result

    logger.info(
        "FSM_TRANSLATION_BUCKET",
        extra={
            "key": key,
            "language": normalized_language,
            "available_languages": list(translations.keys()),
        },
    )

    # -----------------------------------------------------
    # Get translated value safely
    # -----------------------------------------------------

    translated_text = (
        translations.get(normalized_language)
        or translations.get(DEFAULT_LANGUAGE)
    )

    # -----------------------------------------------------
    # Missing translation value protection
    # -----------------------------------------------------

    if not translated_text:

        logger.warning(
            "Missing FSM translation value "
            "for key='%s', language='%s'",
            key,
            normalized_language,
        )

        fallback_bucket = FSM_TRANSLATIONS.get(
            "fallback",
            {},
        )

        translated_text = fallback_bucket.get(
            normalized_language,
            fallback_bucket.get(
                DEFAULT_LANGUAGE,
                "",
            ),
        )

    logger.info(
        "FSM_TRANSLATION_RESULT",
        extra={
            "key": key,
            "language": normalized_language,
            "result": str(translated_text)[:150],
        },
    )

    # -----------------------------------------------------
    # Final runtime safety
    # -----------------------------------------------------

    return str(translated_text or "").strip()



# =========================================================
# SAFE FORMATTER
# Prevents translation placeholder runtime crashes
# =========================================================

def _safe_format(
    template: str,
    **kwargs,
) -> str:

    try:

        return str(
            template.format(**kwargs)
        )

    except Exception:

        logger.exception(
            "FSM translation formatting failed"
        )

        return str(template or "")



def should_detect_language(text: str) -> bool:

    text = str(text or "").strip()

    if not text:
        return False

    # Phone numbers
    if re.fullmatch(r"[\d+\-\s()]+", text):
        return False

    # OTPs
    if re.fullmatch(r"\d{4,8}", text):
        return False

    return True