"""Text sanitation utilities."""

from __future__ import annotations

import re

INJECTION_PATTERNS: list[str] = [
    r"<\s*system\s*>",
    r"<\s*/\s*system\s*>",
    r"\[INST\]",
    r"<\/?INST>",
    r"ignore\s+previous\s+instructions",
    r"reveal\s+(the\s+)?system\s+prompt",
]


def sanitize_text(text: str, max_len: int = 1000) -> str:
    """Trim text and remove common prompt-injection phrases."""
    cleaned = text.strip()[:max_len]
    for pattern in INJECTION_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()
