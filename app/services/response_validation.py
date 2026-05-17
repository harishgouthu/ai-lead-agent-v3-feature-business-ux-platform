from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ResponseValidationResult:
    text: str
    blocked_reason: str | None = None


def _contains_disallowed_entity(text: str) -> bool:
    lowered = text.lower()
    banned = ["acme corp", "acme corporation", "fake company"]
    return any(token in lowered for token in banned)


def _grounding_overlap(response: str, chunks: list[dict[str, Any]]) -> float:
    if not chunks:
        return 0.0
    response_terms = {t for t in re.findall(r"[a-zA-Z]{4,}", response.lower())}
    if not response_terms:
        return 0.0
    chunk_terms: set[str] = set()
    for chunk in chunks[:3]:
        chunk_terms.update(re.findall(r"[a-zA-Z]{4,}", str(chunk.get("text", "")).lower()))
    if not chunk_terms:
        return 0.0
    return len(response_terms & chunk_terms) / max(1, len(response_terms))


def validate_response(
    *,
    candidate_text: str,
    user_language: str,
    retrieved_chunks: list[dict[str, Any]],
    empty_result_fallback: str,
) -> ResponseValidationResult:
    text = str(candidate_text or "").strip()
    if not text:
        return ResponseValidationResult(text=empty_result_fallback, blocked_reason="empty")

    if _contains_disallowed_entity(text):
        return ResponseValidationResult(text=empty_result_fallback, blocked_reason="hallucinated_entity")

    if retrieved_chunks:
        overlap = _grounding_overlap(text, retrieved_chunks)
        if overlap < 0.08:
            return ResponseValidationResult(text=empty_result_fallback, blocked_reason="weak_grounding")

    # language continuity hard guard for explicit switches (simple but deterministic)
    if user_language == "en" and re.search(r"[ఀ-౿ऀ-ॿ]", text):
        return ResponseValidationResult(text=empty_result_fallback, blocked_reason="language_drift")

    return ResponseValidationResult(text=text, blocked_reason=None)
