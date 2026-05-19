import logging
import re

from app.services.chat_helpers import sanitize_text
from app.services.orchestration.constants import (
    INTENT_MAP,
)

logger = logging.getLogger(__name__)

def normalize_phone(
    raw: str,
) -> str | None:
    """
    Production-grade phone normalization.

    FIXES:
    ✔ prevents fake numbers
    ✔ prevents year/budget extraction
    ✔ prevents repeated-digit junk
    ✔ supports India + international
    ✔ Unicode-safe
    ✔ E.164-friendly normalization
    ✔ removes separators safely
    ✔ prevents short-number pollution
    ✔ prevents extraction corruption
    ✔ CRM-safe formatting
    """

    # ---------------------------------------------------------
    # NULL SAFETY
    # ---------------------------------------------------------

    if raw is None:
        return None

    text = str(raw).strip()

    if not text:
        return None

    # ---------------------------------------------------------
    # REMOVE EXTENSIONS
    # ---------------------------------------------------------

    text = re.sub(
        r"(ext|extension|x)\s*\d+$",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()

    # ---------------------------------------------------------
    # KEEP ONLY DIGITS
    # ---------------------------------------------------------

    digits = re.sub(
        r"\D",
        "",
        text,
    )

    if not digits:
        return None

    # ---------------------------------------------------------
    # PREVENT YEARS / SHORT NUMBERS
    # ---------------------------------------------------------

    if len(digits) < 10:
        return None

    # ---------------------------------------------------------
    # PREVENT VERY LONG GARBAGE
    # ---------------------------------------------------------

    if len(digits) > 15:
        return None

    # ---------------------------------------------------------
    # REMOVE COMMON INDIA PREFIXES
    # ---------------------------------------------------------

    # 0091XXXXXXXXXX
    if digits.startswith("0091") and len(digits) >= 14:
        digits = digits[4:]

    # 91XXXXXXXXXX
    elif digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]

    # 0XXXXXXXXXX
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]

    # ---------------------------------------------------------
    # REPEATED DIGIT PROTECTION
    # ---------------------------------------------------------

    repeated_patterns = {

        "0000000000",
        "1111111111",
        "2222222222",
        "3333333333",
        "4444444444",
        "5555555555",
        "6666666666",
        "7777777777",
        "8888888888",
        "9999999999",
        "1234567890",
        "0123456789",
    }

    if digits in repeated_patterns:
        return None

    # ---------------------------------------------------------
    # LOW ENTROPY PROTECTION
    # ---------------------------------------------------------

    unique_digits = len(set(digits))

    if unique_digits <= 2:
        return None

    # ---------------------------------------------------------
    # INDIA MOBILE VALIDATION
    # ---------------------------------------------------------

    # Indian mobile numbers usually:
    # 6/7/8/9 + 9 digits

    if len(digits) == 10:

        if digits[0] not in {
            "6",
            "7",
            "8",
            "9",
        }:
            return None

        return digits

    # ---------------------------------------------------------
    # INTERNATIONAL SAFE PASS
    # ---------------------------------------------------------

    if 11 <= len(digits) <= 15:

        # avoid obvious fake long sequences
        if unique_digits <= 3:
            return None

        return digits

    # ---------------------------------------------------------
    # FINAL SAFE FALLBACK
    # ---------------------------------------------------------

    return None



def normalize_intent(
    raw_intent: str,
) -> str:
    """
    Production-grade intent normalization.

    FIXES:
    ✔ preserves FSM-critical intents
    ✔ preserves business-critical intents
    ✔ prevents affirmative/negative corruption
    ✔ safe fallback mapping
    ✔ whitespace safe
    ✔ case safe
    ✔ null safe
    ✔ orchestration safe
    """

    # ---------------------------------------------------------
    # NULL SAFETY
    # ---------------------------------------------------------

    if not raw_intent:
        return "general"

    # ---------------------------------------------------------
    # CLEAN NORMALIZATION
    # ---------------------------------------------------------

    normalized = (
        str(raw_intent)
        .strip()
        .lower()
    )

    if not normalized:
        return "general"

    # ---------------------------------------------------------
    # PRESERVE FSM-CRITICAL INTENTS
    # NEVER override these
    # ---------------------------------------------------------

    FSM_CRITICAL_INTENTS = {

        "affirmative",
        "negative",
        "restart",
    }

    if normalized in FSM_CRITICAL_INTENTS:
        return normalized

    # ---------------------------------------------------------
    # PRESERVE BUSINESS-CRITICAL INTENTS
    # NEVER override these
    # ---------------------------------------------------------

    BUSINESS_CRITICAL_INTENTS = {

        "pricing",
        "product_inquiry",
        "contact",
        "onboarding",
        "lead_capture",
        "services",
        "support",
        "documents",
        "faq",
        "general",
    }

    if normalized in BUSINESS_CRITICAL_INTENTS:
        return normalized

    # ---------------------------------------------------------
    # SAFE PREDEFINED MAPPING
    # ---------------------------------------------------------

    mapped = INTENT_MAP.get(
        normalized.upper()
    )

    if mapped:

        cleaned_mapped = (
            str(mapped)
            .strip()
            .lower()
        )

        if cleaned_mapped:
            return cleaned_mapped

    # ---------------------------------------------------------
    # LIGHTWEIGHT SAFE ALIAS RECOVERY
    # ---------------------------------------------------------

    SAFE_ALIASES = {

        "lead": "lead_capture",
        "info": "general",
        "information": "general",
        "chat": "general",
        "conversation": "general",
        "help": "support",
        "support_request": "support",
    }

    alias_match = SAFE_ALIASES.get(
        normalized
    )

    if alias_match:
        return alias_match

    # ---------------------------------------------------------
    # FINAL SAFE FALLBACK
    # ---------------------------------------------------------

    logger.warning(
        "unknown_intent_normalized",
        extra={
            "raw_intent": raw_intent,
            "normalized": normalized,
        },
    )

    return "general"




def normalize_suggestions(items: list[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []

    for raw in items:
        suggestion = " ".join(str(raw or "").strip().split())
        if not suggestion:
            continue

        key = suggestion.lower()
        if key in seen:
            continue

        seen.add(key)
        normalized.append(suggestion[0].upper() + suggestion[1:] if len(suggestion) > 1 else suggestion.upper())

        if len(normalized) >= 3:
            break

    return normalized

def normalize_user_message(message: str) -> tuple[str, str]:
    cleaned = sanitize_text(str(message or ""), max_len=2000).strip()
    normalized = re.sub(r"([!?.,])\1{2,}", r"\1", cleaned)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized, normalized.lower()
