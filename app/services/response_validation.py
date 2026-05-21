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
HALLUCINATED_CONTINUITY_PATTERNS = [
    r"thank you for sharing",
    r"based on the information (you|you've) provided",
    r"you researched",
    r"you found",
    r"great to see you've",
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
    fsm_state: str | None = None,
) -> ResponseValidationResult:

    MAX_RESPONSE_CHARS = 3500

    # ─────────────────────────────────────
    # 🔧 NORMALIZATION
    # Preserve multiline formatting
    # ─────────────────────────────────────

    text = re.sub(
        r"[ \t]+",
        " ",
        str(candidate_text or ""),
    ).strip()

    normalized_intent = str(
        intent or "general"
    ).strip().lower()

    normalized_fsm_state = str(
        getattr(
            fsm_state,
            "value",
            fsm_state,
        )
        or ""
    ).strip().lower()

    lowered_text = text.lower()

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
    # 🔴 HARD RESPONSE LIMIT
    # ─────────────────────────────────────

    if len(text) > MAX_RESPONSE_CHARS:

        text = (
            text[:MAX_RESPONSE_CHARS]
            .rstrip()
            + "..."
        )

        lowered_text = text.lower()

    # ─────────────────────────────────────
    # 🔴 HARD ENTITY SAFETY
    # ─────────────────────────────────────

    if _contains_disallowed_entity(text):

        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="hallucinated_entity",
            confidence_tier="blocked",
        )

    # ─────────────────────────────────────
    # 🔴 HALLUCINATED CONTINUITY
    # ─────────────────────────────────────

    if any(
        re.search(pattern, lowered_text)
        for pattern in HALLUCINATED_CONTINUITY_PATTERNS
    ):

        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="hallucinated_continuity",
            confidence_tier="unsafe",
        )

    # ─────────────────────────────────────
    # 🔴 DUPLICATE CTA DETECTION
    # ─────────────────────────────────────

    cta_patterns = [
        "contact us",
        "call us",
        "connect you immediately",
        "talk to sales",
        "our team can contact",
    ]

    repeated_cta_count = sum(
        lowered_text.count(pattern)
        for pattern in cta_patterns
    )

    if repeated_cta_count >= 2:

        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="repeated_cta",
            confidence_tier="warning",
        )

    # ─────────────────────────────────────
    # 🔴 REPEATED LINE DETECTION
    # ─────────────────────────────────────

    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip()
    ]

    duplicate_lines = (
        len(lines)
        - len(set(lines))
    )

    if duplicate_lines >= 2:

        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="repeated_lines",
            confidence_tier="warning",
        )

    # ─────────────────────────────────────
    # 🔴 REPEATED SENTENCE DETECTION
    # ─────────────────────────────────────

    sentences = [
        sentence.strip().lower()
        for sentence in re.split(
            r"[.!?]+",
            text,
        )
        if sentence.strip()
    ]

    duplicate_sentences = (
        len(sentences)
        - len(set(sentences))
    )

    if duplicate_sentences >= 2:

        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="repeated_sentences",
            confidence_tier="warning",
        )

    # ─────────────────────────────────────
    # 🔴 LANGUAGE DRIFT
    # ─────────────────────────────────────

    if (
        user_language == "en"
        and _has_native_script(text)
    ):

        return ResponseValidationResult(
            text=empty_result_fallback,
            blocked_reason="language_drift",
            confidence_tier="unsafe",
        )

    # ─────────────────────────────────────
    # 🔍 RETRIEVAL ANALYSIS
    # ─────────────────────────────────────

    overlap = (
        _grounding_overlap(
            text,
            retrieved_chunks,
        )
        if retrieved_chunks
        else 0.0
    )

    retrieval_strength = (
        _retrieval_strength(
            retrieved_chunks
        )
    )

    # ─────────────────────────────────────
    # 🔴 STRICT VALIDATION
    # pricing/contact/policy
    # ─────────────────────────────────────

    if normalized_intent in STRICT_INTENTS:

        if (
            retrieved_chunks
            and overlap < 0.02
            and retrieval_strength == "weak"
        ):

            return ResponseValidationResult(
                text=empty_result_fallback,
                blocked_reason="weak_grounding",
                confidence_tier="unsafe",
            )

    # ─────────────────────────────────────
    # 🟢 SOFT VALIDATION
    # ─────────────────────────────────────

    elif normalized_intent in SOFT_GROUNDED_INTENTS:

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
    # 🔴 FSM VALIDATION
    # ─────────────────────────────────────

    if normalized_fsm_state in {
        "collecting",
        "confirming",
        "paused",
    }:

        sentence_count = len(
            re.findall(
                r"[.!?]+",
                text,
            )
        )

        # -------------------------------------------------
        # COLLECTING
        # -------------------------------------------------

        if normalized_fsm_state == "collecting":

            if sentence_count > 2:

                return ResponseValidationResult(
                    text=empty_result_fallback,
                    blocked_reason="fsm_verbose_response",
                    confidence_tier="warning",
                )

            forbidden_collecting_phrases = [
                "talk to sales",
                "connect you immediately",
                "special offer",
                "our team can contact",
            ]

            if any(
                phrase in lowered_text
                for phrase in forbidden_collecting_phrases
            ):

                return ResponseValidationResult(
                    text=empty_result_fallback,
                    blocked_reason="fsm_sales_narrative",
                    confidence_tier="warning",
                )

        # -------------------------------------------------
        # CONFIRMING
        # -------------------------------------------------

        elif normalized_fsm_state == "confirming":

            if sentence_count > 3:

                return ResponseValidationResult(
                    text=empty_result_fallback,
                    blocked_reason="fsm_confirming_verbose",
                    confidence_tier="warning",
                )

            if len(text) > 500:

                return ResponseValidationResult(
                    text=empty_result_fallback,
                    blocked_reason="fsm_confirming_too_long",
                    confidence_tier="warning",
                )

        # -------------------------------------------------
        # PAUSED
        # -------------------------------------------------

        elif normalized_fsm_state == "paused":

            forbidden_paused_patterns = [
                r"share.*phone",
                r"share.*mobile",
                r"share.*email",
                r"connect.*immediately",
                r"sales.*team",
            ]

            if any(
                re.search(
                    pattern,
                    lowered_text,
                )
                for pattern in forbidden_paused_patterns
            ):

                return ResponseValidationResult(
                    text=empty_result_fallback,
                    blocked_reason="fsm_paused_violation",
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