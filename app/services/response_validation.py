from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ResponseValidationResult:
    text: str
    blocked_reason: str | None = None
    confidence_tier: str = "trusted"


# ─────────────────────────────────────────────────────────────
# 🔒 HARD SAFETY RULES
# ─────────────────────────────────────────────────────────────

DISALLOWED_ENTITIES = {
    "fake company",
    "guaranteed returns",
    "100% guaranteed",
    "100% returns",
    "guarantees 100% returns",
}

SOFT_GROUNDED_INTENTS = {
    "general",
    "services",
    "about",
    "faq",
}

STRICT_INTENTS = {
    "pricing",
    "contact",
    "policy",
}

GENERIC_UNSAFE_PATTERNS = [
    r"\bas an ai\b",
    r"\bi cannot confirm\b",
    r"\bmaybe try google\b",
]


# ─────────────────────────────────────────────────────────────
# 🔍 ENTITY CHECK
# ─────────────────────────────────────────────────────────────

def _contains_disallowed_entity(text: str) -> bool:
    lowered = str(text or "").lower()

    return any(
        token in lowered
        for token in DISALLOWED_ENTITIES
    )


# ─────────────────────────────────────────────────────────────
# 🔍 TERM EXTRACTION
# ─────────────────────────────────────────────────────────────

def _extract_terms(text: str) -> set[str]:
    return {
        t
        for t in re.findall(
            r"[\w\u0900-\u0D7F]{3,}",
            str(text or "").lower(),
        )
        if len(t) >= 3
    }


# ─────────────────────────────────────────────────────────────
# 🔍 GROUNDING OVERLAP
# ─────────────────────────────────────────────────────────────

def _grounding_overlap(
    response: str,
    chunks: list[dict[str, Any]],
) -> float:
    """
    Measures semantic grounding overlap between:
    - response
    - retrieved chunks

    FINAL FIX:
    ✔ more tolerant
    ✔ avoids false blocking
    ✔ works for conversational paraphrasing
    """

    if not chunks:
        return 0.0

    response_terms = _extract_terms(response)

    if not response_terms:
        return 0.0

    chunk_terms: set[str] = set()

    for chunk in chunks[:5]:
        chunk_terms.update(
            _extract_terms(
                chunk.get("text", "")
            )
        )

    if not chunk_terms:
        return 0.0

    overlap = len(response_terms & chunk_terms)

    return overlap / max(1, min(len(response_terms), 40))


# ─────────────────────────────────────────────────────────────
# 🔍 LANGUAGE DETECTION
# ─────────────────────────────────────────────────────────────

def _has_native_script(text: str) -> bool:
    return bool(
        re.search(r"[\u0900-\u0D7F]", str(text or ""))
    )


# ─────────────────────────────────────────────────────────────
# 🔍 GENERIC FALLBACK DETECTION
# ─────────────────────────────────────────────────────────────

def _contains_generic_unsafe_fallback(text: str) -> bool:
    lowered = str(text or "").lower()

    return any(
        re.search(pattern, lowered)
        for pattern in GENERIC_UNSAFE_PATTERNS
    )


# ─────────────────────────────────────────────────────────────
# 🔍 RETRIEVAL STRENGTH
# ─────────────────────────────────────────────────────────────

def _retrieval_strength(
    chunks: list[dict[str, Any]],
) -> str:
    """
    Lightweight retrieval confidence heuristic.

    ✔ avoids aggressive blocking
    ✔ supports short service chunks
    ✔ tolerant for conversational AI
    """

    if not chunks:
        return "empty"

    lengths = [
        len(str(chunk.get("text", "")).strip())
        for chunk in chunks
    ]

    avg_len = sum(lengths) / max(1, len(lengths))

    total_len = sum(lengths)

    if avg_len >= 120 or total_len >= 240:
        return "strong"

    if avg_len >= 40 or total_len >= 80 or len(chunks) >= 2:
        return "moderate"

    return "weak"


# ─────────────────────────────────────────────────────────────
# ✅ MAIN VALIDATOR
# ─────────────────────────────────────────────────────────────

def validate_response(
    *,
    candidate_text: str,
    user_language: str,
    retrieved_chunks: list[dict[str, Any]],
    empty_result_fallback: str,
    intent: str | None = None,
) -> ResponseValidationResult:

    text = str(candidate_text or "").strip()
    normalized_intent = str(intent or "general").strip().lower()

    # ─────────────────────────────────────
    # 🔴 EMPTY RESPONSE
    # ─────────────────────────────────────
    if not text:
        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="empty",
            confidence_tier="blocked",
        )

    # ─────────────────────────────────────
    # 🔴 HARD ENTITY SAFETY
    # ─────────────────────────────────────
    if _contains_disallowed_entity(text):
        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="hallucinated_entity",
            confidence_tier="blocked",
        )

    # Block responses that drift into native Indic scripts when the active
    # user language is English, even for soft intents.
    if user_language == "en" and _has_native_script(text):
        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="language_drift",
            confidence_tier="unsafe",
        )

    # ─────────────────────────────────────
    # 🔍 RETRIEVAL ANALYSIS
    # ─────────────────────────────────────
    overlap = (
        _grounding_overlap(text, retrieved_chunks)
        if retrieved_chunks
        else 0.0
    )

    retrieval_strength = _retrieval_strength(
        retrieved_chunks
    )

    # ─────────────────────────────────────
    # 🔴 STRICT VALIDATION
    # pricing/contact/policy only
    # ─────────────────────────────────────
    if normalized_intent in STRICT_INTENTS:

        if retrieved_chunks and overlap < 0.02 and retrieval_strength == "weak":
            return ResponseValidationResult(
                text=empty_result_fallback,
                blocked_reason="weak_grounding",
                confidence_tier="unsafe",
            )

    # ─────────────────────────────────────
    # 🟢 SOFT VALIDATION
    # services/general/about/faq
    # ─────────────────────────────────────
    elif normalized_intent in SOFT_GROUNDED_INTENTS:

        # NEVER hard-block conversational summaries
        # unless retrieval is truly empty

        if (
            retrieval_strength == "empty"
            and overlap < 0.01
        ):
            return ResponseValidationResult(
                text=empty_result_fallback,
                blocked_reason="no_grounding",
                confidence_tier="warning",
            )

    # ─────────────────────────────────────
    # 🔴 LANGUAGE DRIFT
    # ─────────────────────────────────────
    # ─────────────────────────────────────
    # 🔴 GENERIC AI FALLBACK
    # ─────────────────────────────────────
    if (
        user_language != "en"
        and _contains_generic_unsafe_fallback(text)
    ):
        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="generic_unsafe_fallback",
            confidence_tier="warning",
        )

    # ─────────────────────────────────────
    # ✅ CONFIDENCE TIERS
    # ─────────────────────────────────────
    if overlap >= 0.12:
        tier = "trusted"

    elif overlap >= 0.04:
        tier = "moderate"

    elif retrieved_chunks:
        tier = "soft"

    else:
        tier = "warning"

    return ResponseValidationResult(
        text=text,
        blocked_reason=None,
        confidence_tier=tier,
    )
