from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ResponseValidationResult:
    text: str
    blocked_reason: str | None = None
    confidence_tier: str = "trusted"


def _contains_disallowed_entity(text: str) -> bool:
    lowered = text.lower()
    banned = ["acme corp", "acme corporation", "fake company", "guaranteed returns", "100% guaranteed"]
    return any(token in lowered for token in banned)


def _grounding_overlap(response: str, chunks: list[dict[str, Any]]) -> float:
    if not chunks:
        return 0.0
    response_terms = {t for t in re.findall(r"[\w\u0900-\u0D7F]{4,}", response.lower())}
    chunk_terms: set[str] = set()
    for chunk in chunks[:4]:
        chunk_terms.update(re.findall(r"[\w\u0900-\u0D7F]{4,}", str(chunk.get("text", "")).lower()))
    if not response_terms or not chunk_terms:
        return 0.0
    return len(response_terms & chunk_terms) / max(1, len(response_terms))


def _has_native_script(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u0D7F]", text))


def validate_response(*, candidate_text: str, user_language: str, retrieved_chunks: list[dict[str, Any]], empty_result_fallback: str) -> ResponseValidationResult:
    text = str(candidate_text or "").strip()
    if not text:
        return ResponseValidationResult(text=empty_result_fallback, blocked_reason="empty", confidence_tier="blocked")

    if _contains_disallowed_entity(text):
        return ResponseValidationResult(text=empty_result_fallback, blocked_reason="hallucinated_entity", confidence_tier="blocked")

    overlap = _grounding_overlap(text, retrieved_chunks) if retrieved_chunks else 0.0
    if retrieved_chunks and overlap < 0.06:
        return ResponseValidationResult(text=empty_result_fallback, blocked_reason="weak_grounding", confidence_tier="unsafe")

    if user_language == "en" and _has_native_script(text):
        return ResponseValidationResult(text=empty_result_fallback, blocked_reason="language_drift", confidence_tier="unsafe")

    if user_language != "en" and re.search(r"\b(as an ai|i cannot confirm|maybe try google)\b", text.lower()):
        return ResponseValidationResult(text=empty_result_fallback, blocked_reason="generic_unsafe_fallback", confidence_tier="warning")

    tier = "trusted" if overlap >= 0.12 or not retrieved_chunks else "warning"
    return ResponseValidationResult(text=text, blocked_reason=None, confidence_tier=tier)
