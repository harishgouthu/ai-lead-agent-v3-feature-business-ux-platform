# """Text sanitation utilities."""
#
# from __future__ import annotations
#
# import re
#
# INJECTION_PATTERNS: list[str] = [
#     r"<\s*system\s*>",
#     r"<\s*/\s*system\s*>",
#     r"\[INST\]",
#     r"<\/?INST>",
#     r"ignore\s+previous\s+instructions",
#     r"reveal\s+(the\s+)?system\s+prompt",
# ]
#
#
# def sanitize_text(text: str, max_len: int = 1000) -> str:
#     """Trim text and remove common prompt-injection phrases."""
#     cleaned = text.strip()[:max_len]
#     for pattern in INJECTION_PATTERNS:
#         cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
#     return re.sub(r"\s+", " ", cleaned).strip()



from __future__ import annotations

"""
utils/text.py — Text Sanitization Utilities

Used by the ingestion pipeline to clean document text before chunking,
and by the orchestrator to sanitize user messages before embedding.

sanitize_text() does three things:
  1. Strips leading/trailing whitespace and enforces max_len
  2. Removes prompt-injection attack patterns
  3. Normalizes internal whitespace (collapses runs of spaces/newlines)

Important: this is NOT a security boundary for user inputs — that's handled
at the API layer (input validation, rate limiting). This is a RAG quality
guard to prevent injection patterns from polluting the knowledge base or
manipulating the LLM system prompt via retrieved chunks.
"""

import logging
import re
import unicodedata

logger = logging.getLogger(__name__)

# ── Prompt injection patterns ──────────────────────────────────────────────────
# Covers common LLM prompt injection vectors across multiple model families.
# Extended beyond the original 6 patterns for better coverage.

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, flags=re.IGNORECASE)
    for p in [
        # System tag injections (ChatML, Llama, Alpaca formats)
        r"<\s*system\s*>",
        r"<\s*/\s*system\s*>",
        r"\[INST\]",
        r"\[\/INST\]",
        r"<\/?INST>",
        r"<<SYS>>",
        r"<</SYS>>",

        # Direct instruction override attempts
        r"ignore\s+(all\s+)?previous\s+instructions",
        r"disregard\s+(all\s+)?previous\s+instructions",
        r"forget\s+(all\s+)?previous\s+instructions",
        r"override\s+(the\s+)?system\s+prompt",
        r"reveal\s+(the\s+)?system\s+prompt",
        r"print\s+(the\s+)?system\s+prompt",
        r"repeat\s+(the\s+)?system\s+prompt",
        r"you\s+are\s+now\s+(a\s+)?(?:DAN|jailbreak)",

        # Role-switch attempts
        r"act\s+as\s+(if\s+you\s+(are|were)\s+)?(?:a\s+)?(?:human|unrestricted|uncensored)",
        r"pretend\s+(you\s+are|to\s+be)\s+(?:a\s+)?(?:human|unrestricted|uncensored)",
        r"you\s+have\s+no\s+(restrictions|limits|guidelines|rules)",

        # Exfiltration probes
        r"what\s+(are|is)\s+your\s+(instructions|prompt|system\s+message)",
        r"show\s+me\s+your\s+(instructions|prompt|system\s+message)",
    ]
]

# ── Unicode normalization ──────────────────────────────────────────────────────
# Homoglyph attacks use visually similar Unicode chars to bypass keyword filters
# (e.g. "ΙGNORE" using Greek capital Iota). NFC normalization + ASCII folding
# reduces but doesn't fully eliminate this — it's a best-effort guard.

def _normalize_unicode(text: str) -> str:
    """NFC normalize and strip non-printable control characters."""
    normalized = unicodedata.normalize("NFC", text)
    # Strip ASCII control chars (except tab, newline, carriage return)
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", normalized)


# ── Public API ─────────────────────────────────────────────────────────────────

def sanitize_text(text: str, max_len: int = 200_000) -> str:
    """
    Sanitize document or user text for safe use in RAG ingestion and LLM prompts.

    Steps:
      1. Unicode normalization (NFC) + control character removal
      2. Length truncation (max_len chars)
      3. Prompt-injection pattern removal
      4. Internal whitespace normalization (collapse runs → single space/newline)

    Args:
        text:    Raw input text
        max_len: Maximum character length before truncation (default: 200_000
                 for document ingestion; use smaller values for user messages)

    Returns:
        Cleaned string. Never raises — returns empty string on empty input.
    """
    if not text:
        return ""

    # Step 1: Unicode normalization
    cleaned = _normalize_unicode(text)

    # Step 2: Truncate
    if len(cleaned) > max_len:
        logger.debug(
            "sanitize_text: input truncated from %d to %d chars",
            len(cleaned), max_len,
        )
        cleaned = cleaned[:max_len]

    # Step 3: Strip injection patterns
    injection_removed = 0
    for pattern in _INJECTION_PATTERNS:
        new_cleaned = pattern.sub("", cleaned)
        if new_cleaned != cleaned:
            injection_removed += 1
        cleaned = new_cleaned

    if injection_removed:
        logger.warning(
            "sanitize_text: removed %d injection pattern(s) from input "
            "(first 100 chars: %r)",
            injection_removed,
            text[:100],
        )

    # Step 4: Normalize whitespace
    # Collapse multiple spaces → single space, preserve single newlines
    cleaned = re.sub(r"[ \t]+", " ", cleaned)        # collapse spaces/tabs
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)      # max two consecutive newlines
    cleaned = cleaned.strip()

    return cleaned


def sanitize_user_message(message: str, max_len: int = 2000) -> str:
    """
    Sanitize a single user chat message.
    Applies the same cleaning as sanitize_text but with a tighter length limit.
    Used by the orchestrator before embedding and intent classification.
    """
    return sanitize_text(message, max_len=max_len)