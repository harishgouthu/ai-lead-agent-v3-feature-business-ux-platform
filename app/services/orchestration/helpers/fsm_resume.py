from __future__ import annotations

import re

from app.services.orchestration.helpers.normalization import normalize_phone


_ACKNOWLEDGEMENTS = {
    "ok",
    "okay",
    "k",
    "kk",
    "fine",
    "thanks",
    "thank you",
    "thank u",
    "thx",
    "hmm",
    "hm",
    "hmmm",
    "mm",
    "alright",
    "cool",
    "great",
    "nice",
    "sure",
    "yes",
    "no",
}

_GREETINGS = {
    "hi",
    "hello",
    "hey",
    "good morning",
    "good afternoon",
    "good evening",
    "namaste",
    "vanakkam",
    "namaskara",
}

_QUESTION_STARTERS = {
    "what",
    "which",
    "who",
    "when",
    "where",
    "why",
    "how",
    "explain",
    "compare",
    "tell",
}

_INFORMATIONAL_TERMS = {
    "service",
    "services",
    "offer",
    "offers",
    "offering",
    "offerings",
    "pricing",
    "price",
    "cost",
    "charges",
    "plans",
    "details",
    "brochure",
}

_CALLBACK_TERMS = {
    "call",
    "callback",
    "contact",
    "tomorrow",
    "today",
    "morning",
    "evening",
    "afternoon",
    "night",
}

_PROPERTY_DETAIL_PATTERN = re.compile(
    r"\b(?:\d+\s*(?:bhk|bed|beds|bedroom|bedrooms)|[1-9]\s?rk)\b",
    re.IGNORECASE,
)

_EMAIL_PATTERN = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    re.IGNORECASE,
)

_NAME_TOKEN_PATTERN = re.compile(r"^[a-z][a-z.'-]{1,39}$", re.IGNORECASE)


def _normalized_message(message: str) -> str:
    lowered = str(message or "").strip().lower()
    lowered = re.sub(r"[!?.,;:]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def is_fsm_resume_candidate(message: str) -> bool:
    """
    Return True when a paused lead FSM should treat the message as lead data.

    The check deliberately accepts compact lead details such as a name, phone,
    city, callback timing, or property size, while rejecting acknowledgements,
    greetings, filler, and informational questions.
    """

    raw = str(message or "").strip()
    normalized = _normalized_message(raw)

    if not normalized:
        return False

    if normalized in _ACKNOWLEDGEMENTS or normalized in _GREETINGS:
        return False

    tokens = normalized.split()

    if raw.rstrip().endswith("?"):
        return False

    if tokens and tokens[0] in _QUESTION_STARTERS:
        return False

    if any(term in tokens for term in _INFORMATIONAL_TERMS):
        return False

    if normalize_phone(raw):
        return True

    if _EMAIL_PATTERN.search(raw):
        return True

    if _PROPERTY_DETAIL_PATTERN.search(normalized):
        return True

    if any(term in tokens for term in _CALLBACK_TERMS):
        return True

    if 1 <= len(tokens) <= 3 and all(_NAME_TOKEN_PATTERN.match(token) for token in tokens):
        return True

    if len(tokens) <= 4 and any(char.isdigit() for char in normalized):
        return True

    return False
