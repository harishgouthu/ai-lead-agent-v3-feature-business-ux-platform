import re
from typing import Any

from app.services.language_intelligence import LanguageIntelligenceEngine
from app.services.orchestration.constants import INJECTION_PATTERNS, INTENT_ALLOWED_CHUNK_TYPES
from app.services.orchestration.helpers.normalization import normalize_suggestions


def sanitize_retrieved_chunks(chunks: list[str]) -> list[str]:
    sanitized: list[str] = []
    seen: set[str] = set()

    for chunk in chunks:
        text = " ".join(str(chunk or "").split()).strip()
        if not text:
            continue
        for pattern in INJECTION_PATTERNS:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)
        text = text[:1000].strip()
        if len(text) < 3:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        sanitized.append(text)
    return sanitized


def generate_suggestions_from_chunks(
    chunks: list[str],
) -> list[str]:
    """
    Production-grade retrieval suggestion generation.

    FIXES:
    ✔ prevents duplicate suggestions
    ✔ prevents awkward truncation
    ✔ avoids metadata-only prompts
    ✔ avoids noisy chunk prompts
    ✔ safer contextual follow-ups
    ✔ multilingual-safe
    ✔ retrieval-safe
    """

    import textwrap

    candidates: set[str] = set()

    if not chunks:
        return []

    for chunk in chunks[:4]:

        text = str(chunk or "").strip()

        if not text:
            continue

        normalized = text.lower()

        # -----------------------------------------------------
        # SKIP VERY SHORT / LOW VALUE CHUNKS
        # -----------------------------------------------------

        if len(text) < 25:
            continue

        # -----------------------------------------------------
        # SAFE SHORTENING
        # -----------------------------------------------------

        short = textwrap.shorten(
            text,
            width=140,
            placeholder="...",
        )

        # -----------------------------------------------------
        # PRICING SIGNALS
        # -----------------------------------------------------

        if any(
            token in normalized
            for token in {
                "price",
                "pricing",
                "fee",
                "cost",
                "quotation",
            }
        ):

            candidates.add(
                "Can you share pricing details for this?"
            )

        # -----------------------------------------------------
        # SERVICES SIGNALS
        # -----------------------------------------------------

        if any(
            token in normalized
            for token in {
                "service",
                "offer",
                "solution",
                "platform",
                "feature",
            }
        ):

            candidates.add(
                "Which service is best for my requirement?"
            )

        # -----------------------------------------------------
        # CONTACT SIGNALS
        # -----------------------------------------------------

        if any(
            token in normalized
            for token in {
                "contact",
                "phone",
                "email",
                "call",
                "support",
            }
        ):

            candidates.add(
                "Can someone from your team contact me?"
            )

        # -----------------------------------------------------
        # EXPLANATION PROMPTS
        # -----------------------------------------------------

        informative_enough = (
            len(short.split()) >= 6
        )

        if informative_enough:

            candidates.add(
                f"Can you explain this in detail: {short}"
            )

    return normalize_suggestions(
        list(candidates)
    )

def is_weak_retrieval(
    chunks: list[dict[str, Any] | str],
    intent: str = "general",
) -> bool:
    """
    Production-safe weak retrieval detector.

    FIXES:
    ✔ prevents false weak retrieval
    ✔ allows short but useful chunks
    ✔ tolerant for services/about/company queries
    ✔ preserves pricing/contact reliability
    ✔ multilingual safe
    ✔ FAQ-safe
    """

    # ─────────────────────────────────────
    # 🔴 NO CHUNKS
    # ─────────────────────────────────────
    if not chunks:
        return True

    normalized_intent = str(intent or "").strip().lower()

    # ─────────────────────────────────────
    # 🔍 CLEAN TEXTS
    # ─────────────────────────────────────
    texts: list[str] = []

    for chunk in chunks:

        if isinstance(chunk, dict):
            text = str(chunk.get("text", "")).strip()
        else:
            text = str(chunk).strip()

        if text:
            texts.append(text)

    if not texts:
        return True

    # ─────────────────────────────────────
    # 🔍 CONTENT TYPES
    # ─────────────────────────────────────
    chunk_types: set[str] = set()

    for chunk in chunks:

        if isinstance(chunk, dict):

            ctype = str(
                chunk.get("type", "")
            ).strip().lower()

            if ctype:
                chunk_types.add(ctype)

    # ─────────────────────────────────────
    # 🔍 LENGTH ANALYSIS
    # ─────────────────────────────────────
    avg_len = (
        sum(len(text) for text in texts)
        / max(1, len(texts))
    )

    total_len = sum(
        len(text)
        for text in texts
    )

    # ─────────────────────────────────────
    # 🟢 HIGH VALUE TYPES
    # NEVER MARK WEAK
    # ─────────────────────────────────────
    HIGH_VALUE_TYPES = {
        "pricing",
        "contact",
        "product_detail",
        "use_cases",
        "about",
    }

    if (
        chunk_types.intersection(HIGH_VALUE_TYPES)
        and total_len >= 40
    ):
        return False

    # ─────────────────────────────────────
    # 🟢 GENERAL/SERVICES TOLERANCE
    # ─────────────────────────────────────
    if normalized_intent in {
        "general",
        "services",
        "about",
        "faq",
    }:

        # conversational chunks are often short
        if avg_len >= 25:
            return False

        # multiple chunks still useful
        if len(texts) >= 2:
            return False

        # enough total context
        if total_len >= 80:
            return False

    # ─────────────────────────────────────
    # 🔴 STRICT INTENTS
    # ─────────────────────────────────────
    if normalized_intent in {
        "pricing",
        "contact",
        "policy",
    }:

        # strict queries need at least some context
        if total_len < 20:
            return True

        return False

    # ─────────────────────────────────────
    # 🔍 FAQ DOMINATION
    # ─────────────────────────────────────
    faq_count = sum(
        1
        for chunk in chunks
        if isinstance(chunk, dict)
        and str(
            chunk.get("type", "")
        ).strip().lower() == "faq"
    )

    # all FAQ + tiny chunks = weak
    if (
        faq_count == len(chunks)
        and avg_len < 25
    ):
        return True

    # ─────────────────────────────────────
    # 🟢 DEFAULT SAFE
    # ─────────────────────────────────────
    return False

def filter_chunks_by_intent(
    intent: str,
    chunks: list[Any],
) -> list[Any]:
    """
    Production-safe intent filtering.

    FIXES:
    ✔ supports dict chunks
    ✔ supports object chunks
    ✔ prevents empty-type corruption
    ✔ multilingual-safe
    ✔ safer fallback handling
    """

    allowed = INTENT_ALLOWED_CHUNK_TYPES.get(
        str(intent or "")
        .strip()
        .lower()
    )

    if not allowed:
        return chunks

    filtered: list[Any] = []

    for chunk in chunks:

        chunk_type = ""

        if isinstance(chunk, dict):

            chunk_type = str(
                chunk.get(
                    "content_type",
                    chunk.get("type", ""),
                )
            ).strip().lower()

        else:

            chunk_type = str(
                getattr(
                    chunk,
                    "content_type",
                    "",
                ) or ""
            ).strip().lower()

        if not chunk_type:
            continue

        if chunk_type in allowed:
            filtered.append(chunk)

    # ---------------------------------------------------------
    # SAFE FALLBACK
    # ---------------------------------------------------------

    # Never hard-drop everything
    # unless filtering truly succeeded

    if not filtered:

        if len(chunks) <= 2:
            return chunks

        return []

    return filtered


def build_retrieval_query(
    message: str,
    requirement: str | None,
    history: list[str] | None = None,
) -> str:
    """
    Production-safe retrieval query builder.

    FIXES:
    ✔ prevents query contamination
    ✔ avoids lead/contact pollution
    ✔ preserves semantic intent
    ✔ safer follow-up handling
    ✔ multilingual-safe
    ✔ avoids duplicated phrases
    ✔ embedding-friendly
    """

    # ─────────────────────────────────────
    # 🔍 CLEAN CURRENT MESSAGE
    # ─────────────────────────────────────
    clean_message = str(message or "").strip()

    clean_message = re.sub(
        r"\s+",
        " ",
        clean_message,
    ).strip()

    if not clean_message:
        return ""

    lowered_message = clean_message.lower()

    # ─────────────────────────────────────
    # 🔍 CLEAN REQUIREMENT
    # ─────────────────────────────────────
    requirement_text = str(
        requirement or ""
    ).strip()

    requirement_text = re.sub(
        r"\s+",
        " ",
        requirement_text,
    ).strip()

    # ─────────────────────────────────────
    # 🔴 TERMS NEVER USED AS RETRIEVAL ANCHORS
    # ─────────────────────────────────────
    BANNED_HISTORY_TERMS = {
        "call me",
        "contact me",
        "phone number",
        "mobile number",
        "reach me",
        "consultation",
        "demo",
        "book now",
        "interested",
    }

    # ─────────────────────────────────────
    # 🔍 FOLLOW-UP DETECTION
    # ─────────────────────────────────────
    FOLLOW_UP_TOKENS = {
        "those",
        "that",
        "it",
        "them",
        "there",
        "same",
        "these",
        "this",
    }

    words = lowered_message.split()

    is_follow_up = (
        len(words) <= 5
        and any(token in words for token in FOLLOW_UP_TOKENS)
    )

    query_parts: list[str] = []

    # ─────────────────────────────────────
    # 🟢 SAFE HISTORY ANCHOR
    # ─────────────────────────────────────
    if is_follow_up and history:

        # use only recent short semantic history
        for item in reversed(history[-2:]):

            anchor = str(item or "").strip()

            if not anchor:
                continue

            lowered_anchor = anchor.lower()

            # remove lead contamination
            if any(
                banned in lowered_anchor
                for banned in BANNED_HISTORY_TERMS
            ):
                continue

            # avoid huge history injection
            if len(anchor.split()) > 8:
                continue

            # avoid duplication
            if lowered_anchor in lowered_message:
                continue

            query_parts.append(anchor)
            break

    # ─────────────────────────────────────
    # 🟢 CURRENT MESSAGE ALWAYS PRIMARY
    # ─────────────────────────────────────
    query_parts.append(clean_message)

    # ─────────────────────────────────────
    # 🟢 OPTIONAL REQUIREMENT CONTEXT
    # ─────────────────────────────────────
    if requirement_text:

        lowered_requirement = requirement_text.lower()

        # avoid contamination
        if not any(
            banned in lowered_requirement
            for banned in BANNED_HISTORY_TERMS
        ):

            # avoid duplication
            if lowered_requirement not in lowered_message:

                # keep only small focused requirements
                if len(requirement_text.split()) <= 12:
                    query_parts.append(requirement_text)

    # ─────────────────────────────────────
    # 🔍 FINAL CLEANUP
    # ─────────────────────────────────────
    final_query = " ".join(query_parts)

    final_query = re.sub(
        r"\s+",
        " ",
        final_query,
    ).strip()

    # ─────────────────────────────────────
    # 🔍 WORD DEDUPLICATION
    # ─────────────────────────────────────
    seen: set[str] = set()
    deduped_words: list[str] = []

    for word in final_query.split():

        normalized = word.lower()

        if normalized not in seen:
            seen.add(normalized)
            deduped_words.append(word)

    final_query = " ".join(deduped_words)

    # embedding-safe length
    return final_query[:300]



language_engine = (
    LanguageIntelligenceEngine()
)


