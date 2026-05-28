from __future__ import annotations

"""
agents/intent.py — Rule-Based Intent Classifier (Fast Fallback)

Classifies a user message into one of five intents using compiled regex patterns.
Used as a fast, deterministic fallback when LLM classification is unavailable
or for pre-filtering before LLM routing.

Intents:
  LEAD      — User wants to be contacted / provide personal details
  INFO      — User wants product/service/pricing information
  SUPPORT   — User has a problem or needs technical help
  CHITCHAT  — Greeting or small talk
  FALLBACK  — No pattern matched (orchestrator handles escalation)

Design notes:
  - Synchronous — no I/O, no await needed
  - Priority ordered: LEAD > INFO > SUPPORT > CHITCHAT
    (capturing lead intent is highest business value)
  - Returns (intent, confidence, runner_up, runner_up_score) tuple
    matching the interface orchestrator.py new(new) expects
  - Multi-pattern scoring — multiple keyword hits raise confidence
  - Context guard phrases prevent false positives
    ("call me crazy" should not match LEAD)
"""

import re
from typing import NamedTuple

# ── Types ──────────────────────────────────────────────────────────────────────

class IntentResult(NamedTuple):
    intent: str
    confidence: float
    runner_up: str | None
    runner_up_score: float


# ── Intent definitions ─────────────────────────────────────────────────────────
# Each entry: (intent_name, regex, base_confidence)
# Higher base_confidence = stronger signal per match

_PATTERNS: list[tuple[str, re.Pattern[str], float]] = [
    (
        "LEAD",
        re.compile(
            r"\b("
            r"call me back|call me at|contact me|reach me|get in touch"
            r"|my name is|i am [a-z]+"
            r"|my (?:phone|mobile|number|email) (?:is|:)"
            r"|phone(?: number)?|callback|book (?:a )?(?:call|demo|meeting|appointment)"
            r"|interested in (?:buying|purchasing|signing up)"
            r"|want to (?:buy|purchase|sign up|register)"
            r"|send me (?:a )?(?:quote|proposal|offer)"
            r")\b",
            re.IGNORECASE,
        ),
        0.80,
    ),
    (
        "INFO",
        re.compile(
            r"\b("
            r"price|pricing|cost|how much|fee|fees|charge|charges|rate|rates"
            r"|details?|information|info|tell me about|explain|what is|what are"
            r"|services?|products?|offering|offer|plan|plans|package|packages"
            r"|features?|benefits?|how (?:does|do|can)|available|availability"
            r"|course|curriculum|syllabus|modules?"
            r")\b",
            re.IGNORECASE,
        ),
        0.70,
    ),
    (
        "SUPPORT",
        re.compile(
            r"\b("
            r"problem|issue|issues|support|help me|not working|broken|error"
            r"|bug|crash|fail(?:ed|ing)?|can(?:not|'t) (?:access|login|connect|use)"
            r"|trouble|stuck|wrong|incorrect|missing|lost|forgot"
            r")\b",
            re.IGNORECASE,
        ),
        0.70,
    ),
    (
        "CHITCHAT",
        re.compile(
            r"^("
            r"hi|hello|hey|yo|hiya|howdy"
            r"|good (?:morning|afternoon|evening|day)"
            r"|what'?s up|how are you|how do you do"
            r"|nice to meet you|thanks?|thank you"
            r")[\s!?.]*$",
            re.IGNORECASE,
        ),
        0.65,
    ),
]

# Phrases that cancel a LEAD match — prevent false positives
# "call me crazy" / "call me old-fashioned" etc.
_LEAD_GUARD = re.compile(
    r"\bcall me (?:crazy|old.fashioned|weird|silly|naive|paranoid|whatever)\b",
    re.IGNORECASE,
)


# ── Public API ─────────────────────────────────────────────────────────────────

def classify_intent(message: str) -> IntentResult:
    """
    Classify a user message into an intent.

    Synchronous — pure regex, no I/O. Can be called directly without await.

    Args:
        message: Raw user message string.

    Returns:
        IntentResult(intent, confidence, runner_up, runner_up_score)
          intent         — winning intent label
          confidence     — 0.0–1.0 score for winning intent
          runner_up      — second-best intent (None if only one matched)
          runner_up_score — score for runner_up (0.0 if none)

    Example:
        result = classify_intent("Can you call me back with pricing details?")
        # IntentResult(intent='LEAD', confidence=0.85, runner_up='INFO', runner_up_score=0.70)
    """
    text = (message or "").strip()
    if not text:
        return IntentResult("FALLBACK", 0.0, None, 0.0)

    scores: dict[str, float] = {}

    for intent, pattern, base_confidence in _PATTERNS:
        matches = pattern.findall(text)
        if not matches:
            continue

        # Guard: cancel weak LEAD matches caused by common false-positive phrases
        if intent == "LEAD" and _LEAD_GUARD.search(text):
            continue

        # Multiple keyword hits increase confidence (capped at 0.97)
        hit_bonus = min(0.15, (len(matches) - 1) * 0.05)
        scores[intent] = min(0.97, base_confidence + hit_bonus)

    if not scores:
        return IntentResult("FALLBACK", 0.0, None, 0.0)

    # Sort by score descending — priority order breaks ties
    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    top_intent, top_score = ranked[0]
    runner_up, runner_up_score = ranked[1] if len(ranked) > 1 else (None, 0.0)

    return IntentResult(
        intent=top_intent,
        confidence=round(top_score, 4),
        runner_up=runner_up,
        runner_up_score=round(runner_up_score, 4),
    )


# ── Async shim ─────────────────────────────────────────────────────────────────
# Orchestrator may call this as async — provide a thin wrapper.

async def classify_intent_async(message: str) -> IntentResult:
    """Async wrapper around classify_intent for orchestrator compatibility."""
    return classify_intent(message)