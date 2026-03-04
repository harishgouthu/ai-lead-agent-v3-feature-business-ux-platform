"""Lightweight rule-based intent classifier used as a safe fallback."""

from __future__ import annotations

import re

from app.agents.prompts import INTENT_PROMPT

_INFO_RE = re.compile(r"\b(price|pricing|cost|course|details|information|services?)\b")
_LEAD_RE = re.compile(r"\b(call me|contact me|name is|phone|callback|quote)\b")
_SUPPORT_RE = re.compile(r"\b(problem|issue|support|help|error|not working)\b")
_CHITCHAT_RE = re.compile(r"\b(hi|hello|hey|good morning|good evening)\b")


async def classify_intent(message: str) -> str:
    """Classify message into one of INFO/LEAD/SUPPORT/CHITCHAT/FALLBACK.

    This is intentionally deterministic and conservative so it can run when LLM
    classification is unavailable.
    """
    text = (message or "").strip().lower()
    if not text:
        return "FALLBACK"

    if _INFO_RE.search(text):
        return "INFO"
    if _LEAD_RE.search(text):
        return "LEAD"
    if _SUPPORT_RE.search(text):
        return "SUPPORT"
    if _CHITCHAT_RE.search(text):
        return "CHITCHAT"

    _ = INTENT_PROMPT
    return "FALLBACK"
