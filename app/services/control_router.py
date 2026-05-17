from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(slots=True)
class ControlDecision:
    action: str
    language: str | None = None


_LANGUAGE_SWITCH_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(telugu\s+lo\s+cheppu|telugu\s+lo|telugu\s+please)\b", re.IGNORECASE), "te"),
    (re.compile(r"\b(hindi\s+me\s+bolo|hindi\s+me|hindi\s+please)\b", re.IGNORECASE), "hi"),
    (re.compile(r"\b(english\s+lo\s+cheppu|english\s+me\s+bolo|english\s+please)\b", re.IGNORECASE), "en"),
]

_AFFIRMATIVE = {"yes", "haan", "avunu", "ok", "okay", "sure"}
_NEGATIVE = {"no", "nah", "vaddu", "nahi", "cancel"}
_RESTART = {"restart", "start over", "reset"}


def route_control_message(message: str) -> ControlDecision:
    text = str(message or "").strip().lower()
    if not text:
        return ControlDecision(action="none")

    for pattern, language in _LANGUAGE_SWITCH_PATTERNS:
        if pattern.search(text):
            return ControlDecision(action="language_switch", language=language)

    if text in _RESTART:
        return ControlDecision(action="restart")
    if text in _AFFIRMATIVE:
        return ControlDecision(action="affirmative")
    if text in _NEGATIVE:
        return ControlDecision(action="negative")

    return ControlDecision(action="none")
