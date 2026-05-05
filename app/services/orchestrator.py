from __future__ import annotations

import asyncio
import logging
import re
from datetime import date
from typing import Any
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.intent import IntentResult, classify_intent
from app.core.redis_pool import get_redis_pool
from app.db.models import (
    Analytics,
    ChannelEnum,
    ChatMessage,
    ChatSession,
    Client,
    Lead,
    LeadCaptureMode,
    LeadFSMState,
    MessageRole,
   TelegramIntegration,
   LeadFlowEvent,
   NotificationDelivery,
   NotificationChannel,
   NotificationStatus,
)
from app.db.session import AsyncSessionLocal
from app.schemas.chat import ChatResponse
from app.services.chat_helpers import (
    sanitize_text,
)
from app.services.fsm import FSMTransitionRequest, transition_fsm
from app.services.llm import complete, token_count
from app.services.retriever import RetrievalRequest, retrieve_with_trace

logger = logging.getLogger(__name__)

# ── Intent normalization ───────────────────────────────────────────────────────

_INTENT_MAP: dict[str, str] = {
    "LEAD":     "lead_capture",
    "INFO":     "general",
    "SUPPORT":  "support",
    "CHITCHAT": "general",
    "FALLBACK": "general",
}

INTENT_PROMPT_HINTS = {
    "general": "Provide helpful, clear, and concise information.",
    "pricing": "Provide clear pricing details. Be specific and structured.",
    "contact": "Provide exact contact details (phone, email, address) clearly.",
    "services": "Explain services clearly with relevant examples or use cases.",
}

INTENT_ALLOWED_CHUNK_TYPES: dict[str, set[str]] = {
    "pricing": {"pricing"},
    "contact": {"contact"},
    "contact_info": {"contact"},
    "services": {"product_detail", "use_cases"},
}

INFO_PATTERN = r"^(what|who|tell|about|explain|define|why|how|can you|i want to know)"

EXPLICIT_LEAD_PHRASES = {
    "call me",
    "contact me",
    "reach me",
    "callback",
    "call back",
    "book demo",
    "schedule demo",
    "need demo",
    "want demo",
    "talk to sales",
    "speak with sales",
    "talk to advisor",
    "speak with advisor",
}

def intent_based_fallback(intent: str) -> list[str]:
    normalized_intent = str(intent or "").strip().lower()

    if normalized_intent == "pricing":
        return [
            "What is the price range?",
            "Do you have different plans?",
            "Can someone explain pricing options?",
        ]

    if normalized_intent == "services":
        return [
            "Which service is best for my needs?",
            "Do you offer customization?",
            "Can I speak with an expert?",
        ]

    if normalized_intent == "contact":
        return [
            "Can someone call me?",
            "What are your contact details?",
            "What are your working hours?",
        ]

    return [
        "What services do you offer?",
        "Can you explain pricing?",
        "Can someone contact me?",
    ]

def _normalize_suggestions(items: list[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []

    for raw in items:
        suggestion = " ".join(str(raw or "").strip().split())
        if not suggestion:
            continue

        key = suggestion.lower()
        if key in seen:
            continue

        seen.add(key)
        normalized.append(suggestion[0].upper() + suggestion[1:] if len(suggestion) > 1 else suggestion.upper())

        if len(normalized) >= 3:
            break

    return normalized


SAFE_FALLBACK_MESSAGE = "I’m here to help with your query. Please share a little more detail so I can assist you."
_INJECTION_PATTERNS = [
    r"ignore\s+previous\s+instructions",
    r"disregard\s+all\s+prior",
    r"system\s*prompt",
    r"developer\s*message",
    r"<\s*script[^>]*>",
    r"```(?:system|tool|developer)?",
]


def _normalize_user_message(message: str) -> tuple[str, str]:
    cleaned = sanitize_text(str(message or ""), max_len=2000).strip()
    normalized = re.sub(r"([!?.,])\1{2,}", r"\1", cleaned)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized, normalized.lower()


import re

def _normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", str(raw or ""))

    if not digits:
        return None

    # 🇮🇳 Handle Indian numbers

    # Case 1: 10-digit valid mobile
    if len(digits) == 10 and digits[0] in "6789":
        return digits

    # Case 2: 91XXXXXXXXXX
    if len(digits) == 12 and digits.startswith("91"):
        if digits[2] in "6789":
            return digits[2:]

    # Case 3: 0XXXXXXXXXX
    if len(digits) == 11 and digits.startswith("0"):
        if digits[1] in "6789":
            return digits[1:]

    return None



def _is_valid_name(name: str) -> bool:
    value = str(name or "").strip()

    if not value:
        return False

    normalized = value.lower()

    # 🚫 Strong blocked words
    blocked = {
        "yes", "no", "ok", "okay", "hi", "hello", "hey",
        "fine", "sure", "hmm", "thanks", "thank you",
        "bro", "sir", "madam"
    }

    if normalized in blocked:
        return False

    # 🚫 Reject sentences like "yes i need", "ok send"
    if len(normalized.split()) > 3:
        return False

    # ✅ Allow alphabets, spaces, hyphen (real-world names)
    if not re.fullmatch(r"[A-Za-z][A-Za-z\s\-]{1,49}", value):
        return False

    # 🚫 Prevent "Yes Kumar", "Ok Ramesh"
    first_word = normalized.split()[0]
    if first_word in blocked:
        return False

    # ✅ Minimum length
    if len(value.replace(" ", "")) < 3:
        return False

    return True

def _sanitize_retrieved_chunks(chunks: list[str]) -> list[str]:
    import re

    if not chunks:
        return []

    sanitized: list[str] = []
    seen: set[str] = set()

    for chunk in chunks:
        text = str(chunk or "").strip()
        if not text:
            continue

        # ─────────────────────────────
        # 🔥 NORMALIZE WHITESPACE
        # ─────────────────────────────
        text = re.sub(r"\s+", " ", text).strip()

        # ─────────────────────────────
        # 🔥 REMOVE HTML TAGS
        # ─────────────────────────────
        text = re.sub(r"<[^>]+>", " ", text)

        # ─────────────────────────────
        # 🔥 REMOVE INJECTION / JUNK PATTERNS
        # ─────────────────────────────
        for pattern in _INJECTION_PATTERNS:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)

        text = re.sub(r"\s+", " ", text).strip()

        # ─────────────────────────────
        # 🔥 FILTER VERY SHORT / LOW-QUALITY TEXT
        # ─────────────────────────────
        if len(text) < 20:
            continue

        if len(text.split()) < 5:
            continue

        # ─────────────────────────────
        # 🔥 LIMIT LENGTH (avoid token waste)
        # ─────────────────────────────
        text = text[:800].strip()

        # ─────────────────────────────
        # 🔥 DEDUPLICATION (CASE-INSENSITIVE)
        # ─────────────────────────────
        key = text.lower()
        if key in seen:
            continue

        seen.add(key)
        sanitized.append(text)

    # ─────────────────────────────
    # 🔥 LIMIT TOP CHUNKS (IMPORTANT)
    # ─────────────────────────────
    return sanitized[:3]

def _generate_suggestions_from_chunks(chunks: list[str]) -> list[str]:
    candidates: list[str] = []

    for chunk in chunks[:4]:
        text = str(chunk or "").strip()
        if not text:
            continue

        short = text[:140].rstrip(" .")
        if any(token in text.lower() for token in ["price", "pricing", "%", "fee", "cost"]):
            candidates.append("Can you share pricing details for this?")
        if any(token in text.lower() for token in ["service", "offer", "solution"]):
            candidates.append("Which service is best for my requirement?")
        if any(token in text.lower() for token in ["contact", "phone", "email", "call"]):
            candidates.append("Can someone from your team contact me?")

        candidates.append(f"Can you explain this in detail: {short}?")

    return _normalize_suggestions(candidates)

def _is_weak_retrieval(
    chunks: list[str],
    intent: str = "general"
) -> bool:

    if not chunks:
        return True

    normalized_intent = str(intent or "").strip().lower()

    INFO_CONTACT_PATTERNS = [
        r"(contact details|phone number|email id|address|office location)",
    ]

    LEAD_CONTACT_PATTERNS = [
        r"(call me|contact me|reach me|schedule call|book call)",
    ]

    msg = normalized_message

    if any(re.search(p, msg) for p in INFO_CONTACT_PATTERNS):
        return "contact_info"

    if any(re.search(p, msg) for p in LEAD_CONTACT_PATTERNS):
        return "lead_capture"

    # ─────────────────────────────
    # 🔥 TRUST SHORT ANSWERS FOR SPECIFIC INTENTS
    # ─────────────────────────────
    if normalized_intent in {"contact", "pricing"}:
        return False

    # ─────────────────────────────
    # 🔥 NORMALIZE TEXTS
    # ─────────────────────────────
    texts = []
    for c in chunks:
        text = c.get("text") if isinstance(c, dict) else str(c)
        text = str(text or "").strip()
        if text:
            texts.append(text)

    if not texts:
        return True

    # ─────────────────────────────
    # 🔥 QUALITY CHECK (NOT LENGTH ONLY)
    # ─────────────────────────────
    valid_chunks = 0

    for text in texts[:3]:  # only check top chunks

        # ignore very short junk
        if len(text) < 20:
            continue

        # must have enough meaningful words
        words = text.split()
        if len(words) < 5:
            continue

        # basic signal words (optional but useful)
        if any(token in text.lower() for token in [
            "price", "cost", "service", "offer", "contact",
            "details", "plan", "features"
        ]):
            valid_chunks += 1
            continue

        # otherwise still count if decent length
        if len(text) > 40:
            valid_chunks += 1

    # ─────────────────────────────
    # 🔥 FINAL DECISION
    # ─────────────────────────────
    return valid_chunks == 0

def _filter_chunks_by_intent(intent: str, chunks: list[Any]) -> list[Any]:
    """
    Filters retrieved chunks based on intent → content_type mapping.

    ✔ Supports both dict and ORM/object chunks
    ✔ Uses INTENT_ALLOWED_CHUNK_TYPES
    ✔ Safe fallback (never returns empty unless input is empty)
    ✔ Prevents silent filtering failures
    """

    normalized_intent = str(intent or "").strip().lower()
    allowed = INTENT_ALLOWED_CHUNK_TYPES.get(normalized_intent)

    # 🟢 No restriction → return all chunks
    if not allowed:
        return chunks

    filtered: list[Any] = []

    for chunk in chunks:
        # Handle dict chunks
        if isinstance(chunk, dict):
            chunk_type = str(
                chunk.get("type") or chunk.get("content_type") or ""
            ).strip().lower()
        else:
            # Handle ORM / object chunks
            chunk_type = str(
                getattr(chunk, "content_type", "") or ""
            ).strip().lower()

        if chunk_type in allowed:
            filtered.append(chunk)

    # 🔥 Safe fallback — never return empty unless input itself is empty
    return filtered if filtered else chunks

def _empty_result_response(intent: str, client_name: str) -> str:
    normalized_intent = str(intent or "").strip().lower()
    if normalized_intent == "pricing":
        return f"I don’t have exact pricing in context yet. Please share your requirement and {client_name} can provide accurate pricing details."
    if normalized_intent == "services":
        return f"I don’t have enough service details in context. I can arrange a quick consultation with {client_name} to recommend the right service."
    if normalized_intent == "contact":
        return "I don’t have contact details in context right now. Please try again later or ask for specific details like phone or email."
    return (
        f"I couldn’t find exact company information in my current knowledge base. "
        f"You can ask about services, pricing, documents, or contact details."
    )





def _should_use_retrieval_first_answer(
    intent: str,
    fsm_state: LeadFSMState,
    retrieved_chunks: list[Any]
) -> bool:
    """
    Decide when retrieval response should be returned directly
    without unnecessary LLM generation.
    """

    # Never bypass FSM flow
    if fsm_state in (
        LeadFSMState.collecting,
        LeadFSMState.confirming,
    ):
        return False

    # No usable retrieval data
    if not retrieved_chunks:
        return False

    # These intents should answer directly from retrieval
    return intent in {
        "general",
        "documents",
        "pricing",
        "services",
        "contact",
    }


def _build_retrieval_first_answer(client_name: str, retrieved_chunks: list[Any]) -> str:
    bullets = []
    for chunk in retrieved_chunks[:2]:
        chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
        c = " ".join(str(chunk_text).split())[:220].rstrip()
        if c:
            bullets.append(f"- {c}")

    if not bullets:
        return f"For {client_name}, here’s what I found."

    return f"For {client_name}, here’s what I found:\n" + "\n".join(bullets)


def _coerce_intent_result(
    classification: Any,
) -> tuple[str, float, str | None, float | None]:
    """
    ELITE+++ Intent coercion

    Normalizes classifier output into:
        (raw_intent, confidence, runner_up, runner_up_score)

    Supports:
      ✔ IntentResult (current)
      ✔ string (fallback)
      ✔ tuple/list (legacy)
      ✔ dict (future-proof)
      ✔ None / malformed (safe fallback)

    Guarantees:
      - Never raises exception
      - Always returns valid tuple
      - Confidence always float (0.0–1.0 safe)
    """

    try:
        # ─────────────────────────────────────
        # 🟢 Current: IntentResult
        # ─────────────────────────────────────
        if isinstance(classification, IntentResult):
            return (
                str(classification.intent or "general"),
                float(classification.confidence or 0.0),
                str(classification.runner_up) if classification.runner_up else None,
                float(classification.runner_up_score)
                if classification.runner_up_score is not None
                else None,
            )

        # ─────────────────────────────────────
        # 🟡 String fallback
        # ─────────────────────────────────────
        if isinstance(classification, str):
            return classification.strip() or "general", 1.0, None, None

        # ─────────────────────────────────────
        # 🟡 Tuple/List fallback
        # ─────────────────────────────────────
        if isinstance(classification, (tuple, list)) and len(classification) >= 4:
            intent = str(classification[0] or "general")
            confidence = float(classification[1] or 0.0)

            runner_up = (
                str(classification[2]) if classification[2] is not None else None
            )

            runner_up_score = (
                float(classification[3])
                if classification[3] is not None
                else None
            )

            return intent, confidence, runner_up, runner_up_score

        # ─────────────────────────────────────
        # 🟡 Dict support (future-proof)
        # ─────────────────────────────────────
        if isinstance(classification, dict):
            return (
                str(classification.get("intent", "general")),
                float(classification.get("confidence", 0.0)),
                classification.get("runner_up"),
                float(classification["runner_up_score"])
                if classification.get("runner_up_score") is not None
                else None,
            )

    except Exception:
        logger.exception("intent_coercion_failed")

    # ─────────────────────────────────────
    # 🔴 FINAL FALLBACK (SAFE)
    # ─────────────────────────────────────
    logger.warning(
        "Unexpected classify_intent result: %r",
        classification,
    )

    return "general", 0.0, None, None

def _normalize_intent(raw_intent: str) -> str:
    """
    Normalize classifier output while preserving business-critical intents.

    ✔ Keeps high-value intents (pricing, inquiry, contact)
    ✔ Maps generic classifier outputs safely
    ✔ Prevents loss of lead signals
    """

    if not raw_intent:
        return "general"

    raw = raw_intent.strip().lower()

    # 🔥 Preserve business-critical intents (DO NOT override)
    if raw in {
        "pricing",
        "product_inquiry",
        "contact",
        "onboarding",
        "lead_capture",
    }:
        return raw

    # 🔄 Fallback to predefined mapping
    return _INTENT_MAP.get(raw_intent.upper(), "general")
def _looks_like_requirement_or_buying_signal(message: str) -> bool:
    import re

    text = str(message or "").strip().lower()
    if not text:
        return False

    # ─────────────────────────────
    # 🔴 HARD BLOCK: informational queries
    # ─────────────────────────────
    if re.match(INFO_PATTERN, text):
        return False

    # ─────────────────────────────
    # 🔴 IGNORE trivial / filler messages
    # ─────────────────────────────
    if text in {
        "hi", "hello", "hey", "ok", "okay", "fine",
        "yes", "no", "thanks", "thank you"
    }:
        return False

    words = text.split()

    # ─────────────────────────────
    # 🔥 STRONG BUYING KEYWORDS (PRIMARY SIGNAL)
    # ─────────────────────────────
    strong_keywords = {
        "need", "want", "looking", "looking for",
        "buy", "purchase", "book", "interested",
        "require", "requirement"
    }

    if any(k in text for k in strong_keywords):
        return True

    # ─────────────────────────────
    # 🔥 COMMERCIAL / PRICING INTENT
    # ─────────────────────────────
    pricing_keywords = {
        "price", "pricing", "cost", "budget",
        "quote", "quotation", "charges", "fees"
    }

    if any(k in text for k in pricing_keywords):
        # must have some context, avoid "what is pricing"
        if len(words) >= 3:
            return True

    # ─────────────────────────────
    # 🔥 STRUCTURED DOMAIN SIGNALS (STRICT)
    # Examples:
    #   "2bhk in hyderabad"
    #   "5 users crm"
    #   "3 seats plan"
    # ─────────────────────────────
    if re.search(r"^\d+\s*(bhk|users?|seats?|people|members?)$", text):
        return True

    if re.search(r"\b\d+\s*(bhk|users?|seats?|people|members?)\b", text):
        if len(words) >= 3:
            return True

    # ─────────────────────────────
    # 🔥 CONSTRAINT EXPRESSIONS (STRICT)
    # Examples:
    #   "under 50L budget"
    #   "below 10k price"
    # ─────────────────────────────
    if re.search(r"(under|below|within|above|between)\s*\d", text):
        if any(k in text for k in {"budget", "price", "cost"}):
            return True

    # ─────────────────────────────
    # 🔥 NUMERIC + DOMAIN CONTEXT (VERY STRICT)
    # Avoid false triggers like "what is acme corp"
    # ─────────────────────────────
    if re.search(r"\b\d+\b", text):
        domain_words = {
            "bhk", "budget", "price", "cost",
            "users", "seats", "plan", "package"
        }
        if any(dw in text for dw in domain_words):
            return True

    # ─────────────────────────────
    # ❌ DEFAULT: NO SIGNAL
    # ─────────────────────────────
    return False
def _is_weak_requirement_text(message: str) -> bool:
    text = str(message or "").strip().lower()
    if not text:
        return True
    return text in {
        "price", "pricing", "budget", "cost", "quote", "quotation", "charges", "fees",
    }
def _apply_intent_correction(intent: str, message: str) -> str:
    import re

    normalized_message = str(message or "").strip().lower()
    if not normalized_message:
        return "general"

    normalized_intent = str(intent or "").strip().lower()

    INFO_CONTACT_PATTERNS = [
        r"(contact details|phone number|email id|address|office location)",
    ]

    LEAD_CONTACT_PATTERNS = [
        r"(call me|contact me|reach me|schedule call|book call)",
    ]

    msg = normalized_message

    if any(re.search(p, msg) for p in INFO_CONTACT_PATTERNS):
        return "contact_info"

    if any(re.search(p, msg) for p in LEAD_CONTACT_PATTERNS):
        return "lead_capture"

    # ─────────────────────────────
    # 🔒 INFORMATIONAL (HARD OVERRIDE)
    # ─────────────────────────────
    INFORMATIONAL_PATTERNS = [
        INFO_PATTERN,
        r"^(can you|could you|i want to know|do you know)\b",

        # Hindi
        r"^(kya|kaise)\b",
        # Telugu
        r"^(enti|cheppu)\b",
        # Tamil
        r"^(enna)\b",
        # Kannada
        r"^(enu)\b",
    ]

    if any(re.match(pattern, normalized_message) for pattern in INFORMATIONAL_PATTERNS):
        return "general"

    # ─────────────────────────────
    # 🔥 HELPER
    # ─────────────────────────────
    def keyword_match(keywords: set[str]) -> bool:
        return any(
            re.search(rf"\b{re.escape(k)}\b", normalized_message)
            for k in keywords
        )

    # ─────────────────────────────
    # 🔥 1. DIRECT LEAD ACTION (USE GLOBAL)
    # ─────────────────────────────
    if keyword_match(EXPLICIT_LEAD_PHRASES):
        return "lead_capture"

    # ─────────────────────────────
    # 🔥 2. CONTACT (INFORMATIONAL)
    # ─────────────────────────────
    CONTACT_INFO_KEYWORDS = {
        "contact details", "phone number", "email",
        "contact info", "how to contact",
        "how can i contact", "where can i contact",
        "how to reach", "how can i reach",
        "where to call", "how do i reach",
    }

    if keyword_match(CONTACT_INFO_KEYWORDS):
        return "contact"

    # ─────────────────────────────
    # 🔥 3. PRICING
    # ─────────────────────────────
    PRICING_KEYWORDS = {
        "pricing", "price", "cost", "fees",
        "charges", "quote", "quotation",
        "plan cost", "plans",
    }

    if keyword_match(PRICING_KEYWORDS):
        if len(normalized_message.split()) >= 2:
            return "pricing"
        return "general"

    # ─────────────────────────────
    # 🔥 4. PRODUCT INQUIRY (SAFE UPGRADE)
    # ─────────────────────────────
    if (
        normalized_intent == "general"
        and _looks_like_requirement_or_buying_signal(normalized_message)
        and len(normalized_message.split()) >= 3
    ):
        return "product_inquiry"

    # ─────────────────────────────
    # 🔁 5. PRESERVE VALID INTENT
    # ─────────────────────────────
    if normalized_intent not in {"", "general"}:
        return normalized_intent

    # ─────────────────────────────
    # 🟢 DEFAULT
    # ─────────────────────────────
    return "general"

def _build_retrieval_query(
    message: str,
    requirement: str | None,
    context_data: dict[str, Any] | None = None
) -> str:

    clean_message = str(message or "").strip().lower()
    requirement_text = str(requirement or "").strip().lower()

    if requirement_text:
        return requirement_text[:300]

    return clean_message[:300]

def _update_intent_history(
    context_data: dict[str, Any],
    intent: str,
    limit: int = 5,
) -> list[str]:

    normalized_intent = str(intent or "general").strip().lower()

    # ─────────────────────────────
    # 🔥 SAFE FETCH
    # ─────────────────────────────
    history = context_data.get("intent_history")
    if not isinstance(history, list):
        history = []

    # normalize existing history
    history = [
        str(i or "general").strip().lower()
        for i in history
        if str(i or "").strip()
    ]

    # ─────────────────────────────
    # 🔥 REDUCE NOISE (GENERAL SPAM)
    # ─────────────────────────────
    if normalized_intent == "general":
        # only keep if last intent is different and history is empty or meaningful
        if history and history[-1] == "general":
            context_data["intent_history"] = history[-limit:]
            return context_data["intent_history"]

    # ─────────────────────────────
    # 🔥 AVOID DUPLICATE APPENDS
    # ─────────────────────────────
    if not history or history[-1] != normalized_intent:
        history.append(normalized_intent)

    # ─────────────────────────────
    # 🔥 TRIM TO LIMIT
    # ─────────────────────────────
    history = history[-limit:]

    # ─────────────────────────────
    # 🔥 FINAL SAVE
    # ─────────────────────────────
    context_data["intent_history"] = history

    return history


def _compute_lead_score(message: str, intent: str, intent_history: list[str]) -> int:
    import re

    text = str(message or "").strip().lower()
    normalized_intent = str(intent or "general").strip().lower()

    score = 0

    # ─────────────────────────────
    # 🔥 1. INTENT WEIGHT (PRIMARY SIGNAL)
    # ─────────────────────────────
    if normalized_intent in {"lead_capture", "contact"}:
        score += 60
    elif normalized_intent == "product_inquiry":
        score += 30
    elif normalized_intent == "pricing":
        score += 20
    elif normalized_intent in {"services", "onboarding"}:
        score += 10

    # ─────────────────────────────
    # 🔥 2. STRONG REQUIREMENT SIGNAL
    # ─────────────────────────────
    if _looks_like_requirement_or_buying_signal(text):
        score += 15

    # ─────────────────────────────
    # 🔥 3. INTENT PERSISTENCE (SESSION BEHAVIOR)
    # ─────────────────────────────
    recent = [str(i or "").strip().lower() for i in intent_history[-3:]]

    if recent.count("product_inquiry") >= 2:
        score += 10

    if (
        len(recent) >= 2
        and recent[-1] == recent[-2]
        and recent[-1] in {"lead_capture", "contact", "product_inquiry"}
    ):
        score += 5

    # ─────────────────────────────
    # 🔥 4. STRUCTURED DOMAIN SIGNAL (STRICT)
    # ─────────────────────────────
    if re.search(r"\b\d+\s*(bhk|users?|seats?|people|members?)\b", text):
        score += 10

    if re.search(r"(under|below|within|above|between)\s*\d", text):
        if any(k in text for k in {"budget", "price", "cost"}):
            score += 10

    # ─────────────────────────────
    # 🔥 5. SOFT KEYWORDS (LIMITED IMPACT)
    # ─────────────────────────────
    weak_keywords = {
        "price", "pricing", "cost", "quote", "budget",
        "demo", "book", "call", "contact", "interested"
    }

    weak_hits = sum(
        1 for token in weak_keywords
        if re.search(rf"\b{re.escape(token)}\b", text)
    )

    score += min(weak_hits, 1) * 3  # reduced influence

    # ─────────────────────────────
    # 🔥 6. NEGATIVE ADJUSTMENT (NOISE FILTER)
    # ─────────────────────────────
    if text in {"hi", "hello", "hey", "ok", "okay", "fine", "thanks"}:
        score = 0

    # ─────────────────────────────
    # FINAL NORMALIZATION
    # ─────────────────────────────
    return max(0, min(int(score), 100))


from app.db.models import ContentTypeEnum

def detect_content_type(intent: str, message: str) -> ContentTypeEnum:
    text = message.lower()

    # 🔥 Advanced semantic detection
    if any(w in text for w in ["how to start", "process", "steps", "register"]):
        return ContentTypeEnum.onboarding

    if any(w in text for w in ["issue", "error", "not working", "problem", "failed"]):
        return ContentTypeEnum.troubleshooting

    if any(w in text for w in ["example", "case", "use case", "scenario"]):
        return ContentTypeEnum.use_cases

    if any(w in text for w in ["pdf", "doc", "document", "brochure"]):
        return ContentTypeEnum.documents

    # 🔽 Standard mapping
    if intent in {"services", "product_inquiry"}:
        return ContentTypeEnum.product_detail

    if intent == "pricing":
        return ContentTypeEnum.pricing

    if intent == "faq":
        return ContentTypeEnum.faq

    if intent == "contact_info":
        return ContentTypeEnum.contact

    if intent == "contact":
        return ContentTypeEnum.contact

    if intent == "about":
        return ContentTypeEnum.about

    return ContentTypeEnum.general



def _build_weak_retrieval_response(
    intent: str,
    client_name: str,
    context_data: dict | None = None,
) -> tuple[str, str | None]:

    normalized = str(intent or "").strip().lower()
    context_data = context_data or {}
    requirement = str(context_data.get("lead_data", {}).get("requirement") or "").strip()

    if normalized == "pricing":
        if requirement:
            return (
                f"I don’t have exact pricing details yet, but based on your requirement, {client_name} can suggest suitable options. "
                "Would you like me to arrange a quick call?",
                "lead_capture",
            )
        return (
            f"I don’t have exact pricing details yet. Could you share your requirement and budget so {client_name} can guide you better?",
            None,
        )

    if normalized == "services":
        if requirement:
            return (
                f"Based on your requirement, {client_name} offers relevant services. "
                "Would you like me to connect you with the team?",
                "lead_capture",
            )
        return (
            "Could you tell me your exact requirement so I can suggest the most suitable service?",
            None,
        )

    if normalized == "contact":
        return (
            f"I don’t have contact details right now. Would you like me to arrange a call from {client_name}?",
            "lead_capture",
        )

    if normalized == "product_inquiry":
        if requirement:
            return (
                f"I don’t have enough details yet, but your requirement looks clear. "
                f"{client_name} can guide you better. Would you like me to connect you?",
                "lead_capture",
            )
        return (
            "Could you share a bit more about what you’re looking for so I can assist you better?",
            None,
        )

    if normalized == "general":
        if requirement:
            return (
                f"I don’t have exact details right now, but based on your requirement, {client_name} can help further. "
                "Would you like me to connect you?",
                "lead_capture",
            )
        return (
            "I may need a bit more detail to help you better. Are you looking for services, pricing, or something specific?",
            None,
        )

    return (
        "Could you share a bit more detail about your requirement so I can assist you better?",
        None,
    )


def _build_prompt(
    client,
    message,
    history,
    retrieved_chunks,
    intent,
    fsm_state=None,
    requirement_context: str | None = None,
    context_data: dict | None = None,
):
    safe_message = sanitize_text(str(message or ""), max_len=2000)
    context_data = context_data or {}

    # 🌐 LANGUAGE + SCRIPT (FINAL)
    language_instruction = """
LANGUAGE + SCRIPT RULE (STRICT BUT NATURAL)

You MUST follow how the user speaks.

1. Detect language ONLY from the CURRENT user message
2. Detect script style from the CURRENT user message
3. Reply in the SAME language and SAME script as the CURRENT message
4. If user mixes languages → reply naturally in the same mixed style
5. If user switches language → switch immediately
6. NEVER force previous language
7. NEVER translate unnecessarily
8. Keep response natural and conversational

If unsure → follow user's latest message style
"""

    # 🧠 CORE BEHAVIOR
    assistant_behavior = f"""
You are an AI assistant for {client.name}.

You support multiple services (real estate, healthcare, education, etc.).

Your role:
- Understand user need clearly
- Provide relevant information
- Guide user toward next step

IMPORTANT RULES:

- ALWAYS prioritize user intent
- NEVER introduce unrelated topics
- NEVER repeat the same question
- NEVER loop conversation
- ALWAYS move conversation forward
- If user already answered → DO NOT ask again
- If user shows requirement → focus ONLY on that

- Keep responses short, clear, and human-like
- Ask only ONE question at a time
"""

    # 🔥 FSM CONTROL
    flow_control = ""

    if fsm_state == "collecting":
        flow_control = """
You are in lead collection mode.

STRICT RULES:
- Ask ONLY for missing field (name or phone)
- DO NOT give extra info
- DO NOT ask anything else
- DO NOT repeat questions
- Move step-by-step
"""

    elif fsm_state == "confirming":
        flow_control = """
You are confirming details.

STRICT RULES:
- Show captured details clearly
- Ask ONLY YES or NO
- No extra explanation
"""

    elif intent == "lead_capture":
        flow_control = """
User shows strong interest.

- Guide toward contact or action
- Ask relevant follow-up only if needed
- Keep response direct and actionable
"""

    # 🎯 INTENT RULES (IMPROVED)
    intent_rules = ""

    if intent == "general":
        intent_rules = """
Provide a clear explanation.
If user shows interest → gently guide toward next step.
"""

    elif intent == "pricing":
        intent_rules = """
Explain pricing clearly using available context.
If exact pricing is not available → ask for requirement and budget.
"""

    elif intent == "contact":
        intent_rules = """
Help user connect with the business.
If details missing → offer to arrange a call.
"""

    elif intent == "product_inquiry":
        intent_rules = """
User has a requirement.

- Understand requirement clearly
- Ask ONE relevant clarification only if needed
- Help user move toward decision
- Suggest next step naturally (not aggressive)
"""

    elif intent == "services":
        intent_rules = """
Explain services clearly.
If user shows interest → guide toward next step.
"""

    elif intent == "documents":
        intent_rules = "List required documents clearly."

    # 🧠 HISTORY (ANTI-REPETITION AWARE)
    history_text = "\n".join(history[-5:]) if history else "No prior conversation."

    # 📦 REQUIREMENT
    requirement_context = str(requirement_context or "").strip()

    # 📚 RETRIEVAL (IMPROVED)
    formatted_chunks = []
    for chunk in retrieved_chunks[:6]:
        text = (
            str(chunk.get("text", "")) if isinstance(chunk, dict)
            else str(chunk)
        ).strip()
        if text:
            formatted_chunks.append(text[:400])

    chunks_text = "\n\n".join(formatted_chunks) if formatted_chunks else "NO_CONTEXT_AVAILABLE"

    # ⚠️ SAFETY + RESPONSE STRUCTURE
    safety_rules = """
RULES:

- Use ONLY provided context
- Do NOT hallucinate
- If context is missing → clearly say you don't have enough info
- Then guide user to next step (ask requirement / suggest action)

RESPONSE STYLE:

- Keep answer concise (2–4 lines max unless needed)
- Use simple language
- Be helpful and natural
- End with a helpful next step when appropriate
"""

    # 🔥 CONVERSION HINT (SMART, NON-AGGRESSIVE)
    conversion_hint = """
CONVERSION GUIDELINE:

- If user shows strong intent → suggest call or next step
- If user is exploring → do NOT push aggressively
- Keep suggestions natural (not salesy)
"""

    # 🔥 FINAL PROMPT
    prompt = f"""
{assistant_behavior}

{language_instruction}

{flow_control}

Intent: {intent}
Instruction: {intent_rules}

===== CONTEXT =====
{chunks_text}

===== HISTORY =====
{history_text}

===== USER REQUIREMENT =====
{requirement_context or "None"}

===== RULES =====
{safety_rules}

===== CONVERSION =====
{conversion_hint}

===== USER MESSAGE =====
{safe_message}

===== FINAL ANSWER =====
"""

    return prompt


def _get_required_fields(client: Client) -> list[str]:
    """
    FINAL PRODUCTION VERSION

    ✔ Only contact fields handled by FSM
    ✔ Removes qualification fields (handled earlier)
    ✔ Prevents bad conversation flow
    ✔ Supports client customization safely
    """

    fields = getattr(client, "required_lead_fields", None)

    # 🔥 Default safe fields (ONLY contact)
    default_fields = ["name", "phone"]

    if not fields:
        return default_fields

    # 🔥 Normalize + clean
    cleaned = [
        str(f).strip().lower()
        for f in fields
        if f and str(f).strip()
    ]

    # 🔥 Remove qualification fields (handled before FSM)
    EXCLUDED_FIELDS = {
        "budget",
        "location",
        "timeline",
        "requirement",
        "intent",
        "query",
    }

    filtered = [f for f in cleaned if f not in EXCLUDED_FIELDS]

    # 🔥 Ensure minimum required fields exist
    if "name" not in filtered:
        filtered.insert(0, "name")

    if "phone" not in filtered:
        filtered.append("phone")

    return filtered

def _build_fsm_reply(
    fsm_state: LeadFSMState,
    context_data: dict[str, Any],
    client_name: str
) -> str:

    lead_data = context_data.get("lead_data")
    if not isinstance(lead_data, dict):
        lead_data = {}

    next_field = str(context_data.get("next_field") or "").strip().lower()

    # ─────────────────────────────
    # 🟡 COLLECTING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.collecting:

        # ✅ ALWAYS respect next_field first
        if next_field == "name":
            return "Great 👍 Could you share your name?"

        if next_field == "phone" and not lead_data.get("phone"):
            return "Thanks. Could you share your phone number?"

        # 🟡 fallback (in case next_field missing)
        if not lead_data.get("name"):
            return "Great 👍 Could you share your name?"

        if not lead_data.get("phone"):
            return "Thanks. Could you share your phone number?"

        # safety fallback
        return "Could you share your details?"

    # ─────────────────────────────
    # 🔵 CONFIRMING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.confirming:

        name = str(lead_data.get("name") or "N/A").strip()
        phone = str(lead_data.get("phone") or "N/A").strip()
        requirement = str(
            lead_data.get("requirement") or "N/A"
        ).strip()

        return (
            "Please confirm your details:\n"
            f"Name: {name}\n"
            f"Phone: {phone}\n"
            f"Requirement: {requirement}\n"
            "Reply YES to confirm or NO to edit."
        )

    # ─────────────────────────────
    # 🟢 DEFAULT
    # ─────────────────────────────
    return f"{client_name} can assist you further."


def _is_lead_complete(lead_data: dict[str, Any], required_fields: list[str]) -> bool:
    return all(str(lead_data.get(f, "")).strip() for f in required_fields)
async def should_trigger_lead_flow(message: str, intent: str) -> bool:
    """Deprecated shim: FSM is the only authority for starting lead flow."""
    return False

async def _handle_lead_fsm(
    db: AsyncSession,
    session: ChatSession,
    message: str,
    intent: str,
    client: Client,
    lead_score: int = 0,
    lead_score_threshold: int = 70,
    is_low_intent: bool = False,
    skip_llm_trigger: bool = False,
) -> tuple[LeadFSMState, dict[str, Any]]:

    import re

    fsm_state = session.lead_fsm_state
    context_data = session.context_data or {}

    if not isinstance(context_data, dict):
        context_data = {}
        session.context_data = context_data

    raw_value = str(message or "").strip()
    raw_lower = raw_value.lower()

    context_data.setdefault("lead_data", {})
    lead_data = context_data["lead_data"]

    required_fields = _get_required_fields(client)

    lead_score_threshold = getattr(client, "lead_score_threshold", lead_score_threshold)

    # ─────────────────────────────
    # 🔒 GLOBAL EXIT
    # ─────────────────────────────
    if client.lead_capture_mode == LeadCaptureMode.disabled:
        return LeadFSMState.idle, context_data

    if fsm_state == LeadFSMState.captured:
        return fsm_state, context_data

    # ─────────────────────────────
    # 🔒 BLOCK NORMAL QUERIES (CRITICAL FIX)
    # ─────────────────────────────
    BLOCK_INTENTS = {"general", "faq", "about", "services", "pricing", "contact_info"}

    if fsm_state == LeadFSMState.idle:
        if intent in BLOCK_INTENTS:
            return LeadFSMState.idle, context_data

    # ─────────────────────────────
    # ❌ IGNORE CONFIRMATION WORDS IN COLLECTION
    # ─────────────────────────────
    if raw_lower in {"yes", "ok", "okay"} and fsm_state == LeadFSMState.collecting:
        return fsm_state, context_data

    # ─────────────────────────────
    # 📞 PHONE EXTRACTION (FIXED)
    # ─────────────────────────────
    phone_match = _normalize_phone(raw_lower)
    if phone_match:
        lead_data["phone"] = phone_match

        missing_fields = [
            f for f in required_fields
            if not str(lead_data.get(f, "")).strip()
        ]

        if missing_fields:
            context_data["next_field"] = missing_fields[0]
            return fsm_state, context_data

        fsm_state, _ = await transition_fsm(
            db,
            FSMTransitionRequest(
                session=session,
                from_state=LeadFSMState.collecting,
                to_state=LeadFSMState.confirming,
                event_type="all_fields_collected",
            ),
        )

        context_data["next_field"] = "confirm"
        return fsm_state, context_data

    # ─────────────────────────────
    # 📧 EMAIL EXTRACTION
    # ─────────────────────────────
    EMAIL_REGEX = r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-z]{2,}"
    email_match = re.search(EMAIL_REGEX, raw_value)
    if email_match:
        email = email_match.group()
        if len(email) <= 254:
            lead_data["email"] = email

    # ─────────────────────────────
    # 👤 NAME EXTRACTION (STRICT FIX)
    # ─────────────────────────────
    if not lead_data.get("name"):
        if _is_valid_name(raw_value) and raw_lower not in {"yes", "ok", "okay"}:
            lead_data["name"] = raw_value.title()

    # ─────────────────────────────
    # 📌 REQUIREMENT
    # ─────────────────────────────
    if (
        lead_score >= 50
        and len(raw_value.split()) >= 3
        and not _is_weak_requirement_text(raw_value)
    ):
        existing = str(lead_data.get("requirement") or "").strip()

        if not existing or len(raw_value.split()) > len(existing.split()):
            lead_data["requirement"] = raw_value

    context_data["lead_data"] = lead_data

    # ─────────────────────────────
    # 🚀 FSM START (FIXED LOGIC)
    # ─────────────────────────────
    if fsm_state == LeadFSMState.idle:

        should_start = False

        if client.lead_capture_mode == LeadCaptureMode.always:
            should_start = True

        elif client.lead_capture_mode == LeadCaptureMode.intent:
            STRONG_INTENTS = {"contact", "lead_capture"}

            if intent in STRONG_INTENTS:
                should_start = True
            elif (
                lead_score >= lead_score_threshold
                and _looks_like_requirement_or_buying_signal(raw_lower)
            ):
                should_start = True

        if should_start:
            missing_fields = [
                f for f in required_fields
                if not str(lead_data.get(f, "")).strip()
            ]

            if missing_fields:
                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.idle,
                        to_state=LeadFSMState.collecting,
                        event_type="lead_flow_started",
                        payload={"intent": intent},
                    ),
                )

                context_data["next_field"] = missing_fields[0]
                return fsm_state, context_data

    # ─────────────────────────────
    # 🧩 COLLECTING (FIXED FLOW)
    # ─────────────────────────────
    if fsm_state == LeadFSMState.collecting:

        missing_fields = [
            f for f in required_fields
            if not str(lead_data.get(f, "")).strip()
        ]

        if missing_fields:
            context_data["next_field"] = missing_fields[0]
            return fsm_state, context_data

        # 🔥 move to confirming when complete
        fsm_state, _ = await transition_fsm(
            db,
            FSMTransitionRequest(
                session=session,
                from_state=LeadFSMState.collecting,
                to_state=LeadFSMState.confirming,
                event_type="all_fields_collected",
                payload={"lead_keys": list(lead_data.keys())},
            ),
        )

        context_data["next_field"] = "confirm"
        return fsm_state, context_data

    # ─────────────────────────────
    # ✅ CONFIRMING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.confirming:

        if re.search(r"\b(yes|confirm|ok|sure)\b", raw_lower):
            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.confirming,
                    to_state=LeadFSMState.captured,
                    event_type="lead_confirmed",
                    payload={"intent": intent},
                ),
            )
            return fsm_state, context_data

        if re.search(r"\b(no|edit|change)\b", raw_lower):
            context_data["lead_data"] = {}
            context_data["next_field"] = required_fields[0]

            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.confirming,
                    to_state=LeadFSMState.collecting,
                    event_type="lead_declined",
                ),
            )
            return fsm_state, context_data

    return fsm_state, context_data

async def _update_analytics(
    db: AsyncSession,
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
    event_id: str | None = None,
) -> None:
    """
    ✔ Atomic UPSERT
    ✔ Redis idempotency
    ✔ JSONB-safe increment (FIXED)
    ✔ Weighted average safe
    ✔ Production stable
    """

    today = date.today()

    # ─────────────────────────────────────
    # 🔴 IDEMPOTENCY (SAFE)
    # ─────────────────────────────────────
    try:
        if event_id:
            redis = await get_redis_pool()
            was_set = await redis.set(event_id, "1", ex=86400, nx=True)
            if not was_set:
                return
    except Exception:
        logger.exception("analytics_idempotency_failed")

    # ─────────────────────────────────────
    # 🔴 SANITIZE
    # ─────────────────────────────────────
    intent = str(intent or "general").strip().lower()
    tokens = max(int(total_tokens or 0), 0)
    retrieval = max(int(retrieval_ms or 0), 0)
    leads = 1 if lead_captured else 0

    try:
        stmt = insert(Analytics).values(
            client_id=client_id,
            date=today,
            total_chats=1,
            leads_captured=leads,
            total_tokens=tokens,
            avg_retrieval_ms=retrieval,
            intent_breakdowns={intent: 1},
        )

        stmt = stmt.on_conflict_do_update(
            index_elements=["client_id", "date"],
            set_={

                # 🔢 COUNTERS
                "total_chats": Analytics.total_chats + 1,
                "total_tokens": Analytics.total_tokens + tokens,
                "leads_captured": Analytics.leads_captured + leads,

                # ⚖️ WEIGHTED AVG (SAFE)
                "avg_retrieval_ms": func.round(
                    (
                        (func.coalesce(Analytics.avg_retrieval_ms, 0)
                         * func.coalesce(Analytics.total_chats, 0))
                        + retrieval
                    )
                    / func.greatest(Analytics.total_chats + 1, 1)
                ),

                # 🧠 FIXED JSONB INCREMENT (CRITICAL)
                "intent_breakdowns": func.jsonb_set(
                    func.coalesce(
                        Analytics.intent_breakdowns,
                        cast("{}", JSONB)
                    ),
                    f'{{{intent}}}',

                    # 🔥 CORRECT CAST CHAIN
                    cast(
                        (
                            func.coalesce(
                                cast(
                                    Analytics.intent_breakdowns[intent].astext,
                                    Integer
                                ),
                                0
                            ) + 1
                        ),
                        JSONB
                    ),

                    True
                ),
            },
        )

        await asyncio.wait_for(db.execute(stmt), timeout=3)

        logger.info(
            "analytics_updated",
            extra={
                "client_id": client_id,
                "intent": intent,
                "tokens": tokens,
                "retrieval_ms": retrieval,
                "lead": leads,
            },
        )

    except asyncio.TimeoutError:
        logger.error("analytics_update_timeout", extra={"client_id": client_id})
        raise

    except Exception as exc:
        logger.exception(
            "analytics_update_failed",
            extra={"client_id": client_id, "error": str(exc)},
        )
        raise

async def enqueue_analytics_event(
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
    event_id: str,   # ✅ REQUIRED
) -> None:
    """
    FINAL ELITE+++ analytics enqueue

    ✔ Timeout protected
    ✔ Non-blocking safe
    ✔ Input sanitized
    ✔ Idempotency-ready (event_id passed)
    ✔ No crash propagation
    ✔ Minimal payload (efficient)
    """

    # ─────────────────────────────────────
    # 🔴 Basic validation (cheap & safe)
    # ─────────────────────────────────────
    if not client_id or not event_id:
        logger.warning(
            "analytics_enqueue_invalid_input",
            extra={"client_id": client_id, "event_id": event_id},
        )
        return

    try:
        payload = {
            "client_id": client_id,
            "intent": str(intent or "general"),
            "total_tokens": max(int(total_tokens or 0), 0),
            "retrieval_ms": max(int(retrieval_ms or 0), 0),
            "lead_captured": bool(lead_captured),
            "event_id": event_id,   # ✅ FIXED
        }

        redis = await get_redis_pool()

        # 🔴 Timeout protection (CRITICAL)
        await asyncio.wait_for(
            redis.enqueue_job(
                "process_analytics_event",
                payload["client_id"],
                payload["intent"],
                payload["total_tokens"],
                payload["retrieval_ms"],
                payload["lead_captured"],
                payload["event_id"],
            ),
            timeout=5,
        )

    except asyncio.TimeoutError:
        logger.error(
            "analytics_enqueue_timeout",
            extra={"client_id": client_id},
        )

    except Exception as exc:
        logger.exception(
            "analytics_enqueue_failed",
            extra={
                "client_id": client_id,
                "error": str(exc),
            },
        )



async def process_analytics_event(
    ctx,
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
    event_id: str | None = None,
):
    """
    FINAL ELITE+++ analytics worker (FIXED)

    ✔ Timeout-safe
    ✔ Retry-safe (ARQ compatible)
    ✔ Idempotent-ready
    ✔ Defensive input validation
    ✔ Safe DB lifecycle (FIXED)
    ✔ Automatic rollback (FIXED)
    ✔ No dirty transactions (FIXED)
    """

    # ─────────────────────────────────────
    # 🔴 Basic validation
    # ─────────────────────────────────────
    if not client_id:
        logger.warning("analytics_event_invalid_client_id")
        return

    intent = str(intent or "general")
    total_tokens = max(int(total_tokens or 0), 0)
    retrieval_ms = max(int(retrieval_ms or 0), 0)
    lead_captured = bool(lead_captured)

    try:
        # ✅ NEW SESSION PER JOB (CRITICAL FIX)
        async with AsyncSessionLocal() as db:

            try:
                # ✅ AUTO TRANSACTION MANAGEMENT (NO manual commit)
                async with db.begin():

                    # ─────────────────────────────
                    # 🔴 Timeout protection
                    # ─────────────────────────────
                    await asyncio.wait_for(
                        _update_analytics(
                            db=db,
                            client_id=client_id,
                            intent=intent,
                            total_tokens=total_tokens,
                            retrieval_ms=retrieval_ms,
                            lead_captured=lead_captured,
                            event_id=event_id,
                        ),
                        timeout=8,
                    )

                # ✅ commit handled automatically by db.begin()

            except asyncio.TimeoutError:
                # 🔴 IMPORTANT: rollback before re-raise
                await db.rollback()

                logger.error(
                    "analytics_event_timeout",
                    extra={
                        "client_id": client_id,
                        "intent": intent,
                    },
                )

                raise  # allow ARQ retry

            except Exception as inner_exc:
                # 🔴 CRITICAL FIX: rollback dirty transaction
                await db.rollback()

                logger.exception(
                    "analytics_event_failed_inner",
                    extra={
                        "client_id": client_id,
                        "intent": intent,
                        "error": str(inner_exc),
                    },
                )

                raise

    except Exception as outer_exc:
        # 🔴 Outer safety (no DB access here)
        logger.exception(
            "analytics_event_failed",
            extra={
                "client_id": client_id,
                "intent": intent,
                "error": str(outer_exc),
            },
        )

        # ✅ Let ARQ retry
        raise


async def process_analytics_batch(ctx, events: list):
    """
    ELITE+++ batch analytics processor

    ✔ Safe event parsing (no crashes)
    ✔ Groups per (client_id, date)
    ✔ Row-level locking
    ✔ Correct weighted averages
    ✔ Handles invalid data safely
    ✔ Rollback-safe
    ✔ Single commit
    """

    if not events:
        return

    db: AsyncSession | None = None
    try:
        async with AsyncSessionLocal() as db:

            grouped: dict[tuple[str, date], dict] = {}

            # ─────────────────────────────────────
            # 🔴 Safe event parsing
            # ─────────────────────────────────────
            for e in events:

                if not isinstance(e, dict):
                    logger.warning("Invalid analytics event (skipped): %r", e)
                    continue

                client_id = e.get("client_id")
                if not client_id:
                    continue

                intent = str(e.get("intent", "general"))
                tokens = max(int(e.get("total_tokens", 0) or 0), 0)
                retrieval = max(int(e.get("retrieval_ms", 0) or 0), 0)
                lead = bool(e.get("lead_captured", False))

                key = (client_id, date.today())

                grouped.setdefault(key, {
                    "total_chats": 0,
                    "tokens": 0,
                    "retrieval_sum": 0,
                    "retrieval_count": 0,
                    "leads": 0,
                    "intents": {},
                })

                g = grouped[key]

                g["total_chats"] += 1
                g["tokens"] += tokens
                g["retrieval_sum"] += retrieval
                g["retrieval_count"] += 1

                if lead:
                    g["leads"] += 1

                g["intents"][intent] = g["intents"].get(intent, 0) + 1

            # ─────────────────────────────────────
            # 🔴 Apply grouped updates
            # ─────────────────────────────────────
            for (client_id, day), data in grouped.items():

                result = await db.execute(
                    select(Analytics)
                    .where(
                        Analytics.client_id == client_id,
                        Analytics.date == day,
                    )
                    .with_for_update()
                )

                analytics = result.scalar_one_or_none()

                # ─────────────────────────
                # 🆕 Create row
                # ─────────────────────────
                if analytics is None:
                    avg_retrieval = int(
                        data["retrieval_sum"] / max(1, data["retrieval_count"])
                    )

                    analytics = Analytics(
                        client_id=client_id,
                        date=day,
                        total_chats=data["total_chats"],
                        leads_captured=data["leads"],
                        total_tokens=data["tokens"],
                        avg_retrieval_ms=avg_retrieval,
                        intent_breakdowns=data["intents"],
                    )
                    db.add(analytics)
                    continue

                # ─────────────────────────
                # 🔄 Update existing
                # ─────────────────────────
                prior_chats = max(analytics.total_chats or 0, 0)
                new_chats = data["total_chats"]
                new_total = prior_chats + new_chats

                analytics.total_chats = new_total
                analytics.total_tokens = max(
                    (analytics.total_tokens or 0) + data["tokens"], 0
                )
                analytics.leads_captured = max(
                    (analytics.leads_captured or 0) + data["leads"], 0
                )

                # 🔥 weighted average (correct)
                prev_avg = analytics.avg_retrieval_ms or 0
                new_avg = int(
                    data["retrieval_sum"] / max(1, data["retrieval_count"])
                )

                analytics.avg_retrieval_ms = int(
                    ((prev_avg * prior_chats) + (new_avg * new_chats))
                    / max(1, new_total)
                )

                # 🔥 merge intent breakdowns safely
                breakdowns = dict(analytics.intent_breakdowns or {})

                for k, v in data["intents"].items():
                    breakdowns[k] = breakdowns.get(k, 0) + int(v)

                analytics.intent_breakdowns = breakdowns

            # ─────────────────────────────────────
            # ✅ Commit once
            # ─────────────────────────────────────
            await db.commit()

    except Exception as exc:
        # 🔴 CRITICAL FIX: rollback
        if db is not None:
            try:
                await db.rollback()
            except Exception:
                pass

        logger.exception(
            "analytics_batch_failed",
            extra={
                "error": str(exc),
                "batch_size": len(events),
            },
        )



async def process_chat_message(
    db: AsyncSession,
    *,
    client: Client,
    client_id: str,
    message: str,
    session_external_id: str,
    channel: ChannelEnum,
) -> ChatResponse:

    client_name = str(getattr(client, "name", "") or "Our team")

    def _safe_context_ref(session_obj: ChatSession) -> dict[str, Any]:
        data = session_obj.context_data
        if not isinstance(data, dict):
            data = {}
            session_obj.context_data = data
        if not isinstance(data.get("lead_data"), dict):
            data["lead_data"] = {}
        if not isinstance(data.get("intent_history"), list):
            data["intent_history"] = []
        return data

    def _prepare_reply(text: str, context_data: dict[str, Any]) -> str | None:
        response = str(text or "").strip()
        if not response:
            return None

        last = context_data.get("last_bot_message")

        # Allow repeat if FSM expects same field again
        if last and last.strip().lower() == response.strip().lower():
            if context_data.get("next_field"):
                context_data["last_bot_message"] = response
                return response
            return None

        context_data["last_bot_message"] = response
        return response

    def _safe_update_lead_values(target: dict[str, Any], source: dict[str, Any]) -> None:
        name = str(source.get("name") or "").strip()
        phone = _normalize_phone(source.get("phone") or "")
        requirement = str(source.get("requirement") or "").strip()
        if _is_valid_name(name):
            target["name"] = name
        if phone:
            target["phone"] = phone
        if requirement:
            target["requirement"] = requirement

    try:
        async with asyncio.timeout(60):
            clean_message, clean_message_lower = _normalize_user_message(message or "")
            message_tokens = clean_message.split()

            session = (
                await db.execute(
                    select(ChatSession)
                    .with_for_update()
                    .where(ChatSession.client_id == client_id, ChatSession.external_id == session_external_id)
                )
            ).scalar_one_or_none()

            if session is None:
                session = ChatSession(
                    client_id=client_id,
                    external_id=session_external_id,
                    channel=channel,
                    lead_fsm_state=LeadFSMState.idle,
                    context_data={"initial_query": clean_message},
                )
                db.add(session)
                await db.flush()

            session_id = str(session.id)
            context_data = _safe_context_ref(session)

            if not clean_message or not message_tokens:
                return ChatResponse(session_id=session_id, message=context_data.get("last_bot_message") or SAFE_FALLBACK_MESSAGE, intent="general", lead_fsm_state=session.lead_fsm_state, retrieved_chunk_ids=[], retrieval_trace_id=None, suggestions=[])

            if clean_message_lower in {"hi", "hello", "hey"}:
                return ChatResponse(session_id=session_id, message=f"Hello! How can {client_name} assist you today?", intent="general", lead_fsm_state=session.lead_fsm_state, retrieved_chunk_ids=[], retrieval_trace_id=None, suggestions=[])

            trivial_replies = {"ok", "okay", "thanks", "thank you", "thx", "hmm", "hmmm", "k", "fine", "cool", "👍", "👌", "🙂"}
            always_allow_short = {"yes", "no", "confirm", "edit"}
            if session.lead_fsm_state == LeadFSMState.idle and clean_message_lower in trivial_replies and clean_message_lower not in always_allow_short and not _looks_like_requirement_or_buying_signal(clean_message):
                return ChatResponse(session_id=session_id, message=context_data.get("last_bot_message") or SAFE_FALLBACK_MESSAGE, intent="general", lead_fsm_state=session.lead_fsm_state, retrieved_chunk_ids=[], retrieval_trace_id=None, suggestions=[])

            context_data.setdefault("initial_query", clean_message)
            context_data["last_user_message"] = clean_message
            context_data["script_type"] = "native" if re.search(r'[ऀ-ॿ஀-௿ఀ-౿ಀ-೿]', clean_message) else "roman"

            detected_phone = _normalize_phone(clean_message)
            if detected_phone:
                context_data["last_known_phone"] = detected_phone

            if len(clean_message.split()) <= 2 and _is_valid_name(clean_message):
                context_data["last_known_name"] = clean_message.strip()

            user_idempotency_key = f"{session_id}:{hash(clean_message)}"
            user_message = (
                await db.execute(
                    select(ChatMessage).where(ChatMessage.idempotency_key == user_idempotency_key)
                )
            ).scalar_one_or_none()
            if user_message is None:
                user_message = ChatMessage(
                    session_id=session_id,
                    role=MessageRole.user,
                    content=clean_message,
                    tokens_used=token_count(clean_message),
                    idempotency_key=user_idempotency_key,
                )
                db.add(user_message)
                await db.flush()

            raw_intent, *_ = _coerce_intent_result(classify_intent(clean_message))
            final_intent = _apply_intent_correction(_normalize_intent(raw_intent), clean_message)
            content_type = detect_content_type(final_intent, message)
            context_data["content_type"] = content_type
            if context_data.get("post_capture"):
                final_intent = "general"
            # 🔒 HARD INFORMATIONAL SAFETY (CRITICAL)
            if re.match(INFO_PATTERN, clean_message_lower):
                final_intent = "general"

            intent_history = _update_intent_history(context_data, final_intent)
            scoring_message = (
                context_data.get("lead_data", {}).get("requirement")
                or clean_message
            )
            lead_score = _compute_lead_score(scoring_message, final_intent, intent_history)
            context_data["lead_score"] = lead_score
            context_data["lead_type"] = "HOT" if lead_score >= 80 else "WARM" if lead_score >= 50 else "COLD"
            context_data["last_intent"] = final_intent

            threshold = getattr(client, "lead_score_threshold", 70)

            # 🔥 NEW: decide whether to skip FSM
            skip_fsm = content_type in {
                ContentTypeEnum.faq,
                ContentTypeEnum.about,
                ContentTypeEnum.documents,
            }

            if session.lead_fsm_state == LeadFSMState.idle and clean_message_lower in {"yes", "ok", "okay"}:
                return ChatResponse(
                    session_id=session_id,
                    message=context_data.get("last_bot_message") or SAFE_FALLBACK_MESSAGE,
                    intent="general",
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            should_run_fsm = (
                not skip_fsm
                and (
                    session.lead_fsm_state != LeadFSMState.idle
                    or lead_score >= threshold
                )
            )

            if should_run_fsm:
                prev_fsm_state = session.lead_fsm_state
                _, new_context = await _handle_lead_fsm(
                    db=db,
                    session=session,
                    message=clean_message,
                    intent=final_intent,
                    client=client,
                    lead_score=lead_score,
                    lead_score_threshold=threshold,
                    is_low_intent=False,
                    skip_llm_trigger=False,
                )
                await db.refresh(session)
                session.context_data = new_context
                context_data = new_context
                if prev_fsm_state != session.lead_fsm_state:
                    db.add(LeadFlowEvent(
                        session_id=session_id,
                        client_id=client_id,
                        event_type="fsm_transition",
                        from_state=str(prev_fsm_state.value if prev_fsm_state else "idle"),
                        to_state=str(session.lead_fsm_state.value if session.lead_fsm_state else "idle"),
                        message_snapshot=clean_message[:2000],
                        payload={},
                    ))

            # Hard FSM priority: active FSM must reply and return before retrieval/LLM.
            if session.lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
                lead_reply = _prepare_reply(
                    _build_fsm_reply(session.lead_fsm_state, context_data, client_name),
                    context_data
                )

                session.context_data = context_data

                if lead_reply is None:
                    await db.commit()
                    return ChatResponse(
                        session_id=session_id,
                        message=context_data.get("last_bot_message") or SAFE_FALLBACK_MESSAGE,
                        intent=final_intent,
                        lead_fsm_state=session.lead_fsm_state,
                        retrieved_chunk_ids=[],
                        retrieval_trace_id=None,
                        suggestions=[],
                        is_lead_captured=False,
                        lead_data=context_data.get("lead_data", {}),
                    )

                db.add(ChatMessage(
                    session_id=session_id,
                    role=MessageRole.assistant,
                    content=lead_reply,
                    tokens_used=token_count(lead_reply)
                ))

                await db.commit()

                return ChatResponse(
                    session_id=session_id,
                    message=lead_reply,
                    intent=final_intent,
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                    is_lead_captured=False,
                    lead_data=context_data.get("lead_data", {}),
                )
            if final_intent == "contact_info":
                return ChatResponse(
                    session_id=session_id,
                    message=_get_contact_details_response(client),
                    intent="contact",
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            retrieved_chunks: list[dict[str, Any]] = []
            retrieved_chunk_ids: list[int] = []
            retrieval_trace_id: int | None = None
            retrieval = None
            skip_retrieval = (
                session.lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}
                or final_intent == "lead_capture"
            )

            lead_data = context_data.get("lead_data", {})
            requirement_context = str(lead_data.get("requirement") or "").strip()
            retrieval_query = _build_retrieval_query(clean_message, requirement_context, context_data)

            if not skip_retrieval:
                try:
                    retrieval = await asyncio.wait_for(retrieve_with_trace(db, RetrievalRequest(query=retrieval_query, client_id=client_id, session_id=session_id, message_id=int(user_message.id), intent=final_intent, fsm_state=session.lead_fsm_state.value, requirement_context=requirement_context, content_type=context_data.get("content_type"))), timeout=5)
                    retrieval_trace_id = retrieval.trace_id if retrieval else None
                    for c in (retrieval.chunks if retrieval else []):
                        text = str(getattr(c, "content", "") or "").strip()
                        if not text:
                            continue
                        item = {"text": text}
                        if getattr(c, "content_type", None):
                            item["type"] = getattr(c, "content_type")
                        if getattr(c, "id", None):
                            item["id"] = int(c.id)
                            retrieved_chunk_ids.append(int(c.id))
                        retrieved_chunks.append(item)
                    retrieved_chunks = _filter_chunks_by_intent(final_intent, retrieved_chunks)
                except asyncio.TimeoutError:
                    logger.exception("retrieval_timeout", extra={"client_id": client_id, "session_id": session_id, "intent": final_intent})
                except Exception:
                    logger.exception("retrieval_failed", extra={"client_id": client_id, "session_id": session_id, "intent": final_intent})

            sanitized_chunks = _sanitize_retrieved_chunks([c.get("text", "") for c in retrieved_chunks])
            retrieval_first = (
                sanitized_chunks
                and not _is_weak_retrieval([{"text": t} for t in sanitized_chunks], final_intent)
                and _should_use_retrieval_first_answer(final_intent, session.lead_fsm_state, retrieved_chunks)
                and final_intent != "lead_capture"
            )

            if retrieval_first:
                assistant_text = _build_retrieval_first_answer(client_name, [{"text": t} for t in sanitized_chunks])
            else:
                history = (await db.execute(select(ChatMessage.role, ChatMessage.content).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id.desc()).limit(5))).all()
                formatted_history = [f"{getattr(r, 'value', str(r or 'user'))}: {str(c).strip()[:200]}" for r, c in reversed(history) if str(c or "").strip()]
                prompt = _build_prompt(client, clean_message, history=formatted_history, retrieved_chunks=retrieved_chunks, intent=final_intent, fsm_state=session.lead_fsm_state.value if session.lead_fsm_state else None, requirement_context=requirement_context, context_data=context_data)
                fallback_message = _empty_result_response(final_intent, client_name)
                try:
                    assistant_text = await complete(prompt, fallback_message=fallback_message)
                except Exception:
                    logger.exception("llm_generation_failed")
                    assistant_text = fallback_message
                if not assistant_text:
                    assistant_text = fallback_message

            should_add_cta = (
                    session.lead_fsm_state == LeadFSMState.idle
                    and not context_data.get("lead_data")
                    and context_data.get("lead_score", 0) >= 80
                    and "arrange a quick call" not in assistant_text.lower()
                    and final_intent not in {"general", "contact"}
                    and not re.match(INFO_PATTERN, clean_message_lower)
                    and not context_data.get("post_capture")
            )
            if should_add_cta:
                assistant_text += "\n\nWould you like me to arrange a quick call right now?"

            prepared_assistant = _prepare_reply(assistant_text, context_data)
            if prepared_assistant is None:
                session.context_data = context_data
                await db.commit()
                return ChatResponse(session_id=session_id, message=context_data.get("last_bot_message") or SAFE_FALLBACK_MESSAGE, intent=final_intent, lead_fsm_state=session.lead_fsm_state, retrieved_chunk_ids=retrieved_chunk_ids, retrieval_trace_id=retrieval_trace_id, suggestions=_generate_suggestions_from_chunks([c.get("text", "") for c in retrieved_chunks]), is_lead_captured=False, lead_data=context_data.get("lead_data", {}))

            assistant_idempotency_key = f"{session_id}:{hash(prepared_assistant)}"
            existing_assistant_msg = (
                await db.execute(
                    select(ChatMessage).where(ChatMessage.idempotency_key == assistant_idempotency_key)
                )
            ).scalar_one_or_none()
            if existing_assistant_msg is None:
                db.add(ChatMessage(
                    session_id=session_id,
                    role=MessageRole.assistant,
                    content=prepared_assistant,
                    tokens_used=token_count(prepared_assistant),
                    idempotency_key=assistant_idempotency_key,
                ))

            captured_lead_data = context_data.get("lead_data", {}) if session.lead_fsm_state == LeadFSMState.captured else {}
            lead_just_captured = session.lead_fsm_state == LeadFSMState.captured
            phone = _normalize_phone(captured_lead_data.get("phone") or "") or _normalize_phone(context_data.get("last_known_phone") or "")
            captured_name = str(captured_lead_data.get("name") or "").strip()
            fallback_name = str(context_data.get("last_known_name") or "").strip()
            name = (
                captured_name if _is_valid_name(captured_name)
                else fallback_name if _is_valid_name(fallback_name)
                else context_data.get("last_known_name", "")
            )
            requirement = str(captured_lead_data.get("requirement") or "").strip() or str(context_data.get("initial_query") or "User inquiry")
            email = str(captured_lead_data.get("email") or "").strip()

            existing_lead = None
            lead_id = None
            if lead_just_captured and phone and name and not context_data.get("lead_saved"):
                existing_lead = (await db.execute(select(Lead).where(Lead.client_id == client_id, Lead.phone == phone))).scalars().first()
                stmt = insert(Lead).values(
                    client_id=client_id,
                    session_id=session_id,
                    name=name,
                    phone=phone,
                    requirement=requirement,
                    source=channel,
                    is_repeat=bool(existing_lead),
                    last_message=requirement,
                    lead_type=context_data.get("lead_type"),
                    lead_score=context_data.get("lead_score"),
                    email=email or None,
                ).on_conflict_do_update(
                    index_elements=["client_id", "phone"],
                    set_={
                        "name": func.coalesce(insert(Lead).excluded.name, Lead.name),
                        "requirement": func.coalesce(insert(Lead).excluded.requirement, Lead.requirement),
                        "last_message": func.coalesce(insert(Lead).excluded.last_message, Lead.last_message),
                        "email": func.coalesce(insert(Lead).excluded.email, Lead.email),
                        "is_repeat": True,
                        "updated_at": func.now(),
                        "lead_type": func.coalesce(insert(Lead).excluded.lead_type, Lead.lead_type),
                        "lead_score": func.coalesce(insert(Lead).excluded.lead_score, Lead.lead_score),
                    },
                )
                result = await db.execute(stmt)
                lead_id = (
                    existing_lead.id
                    if existing_lead
                    else result.inserted_primary_key[0]
                )
                db.add(LeadFlowEvent(
                    session_id=session_id,
                    client_id=client_id,
                    event_type="lead_captured",
                    from_state="collecting",
                    to_state="captured",
                    message_snapshot=clean_message[:2000],
                    payload={"phone": phone, "name": name},
                ))
                context_data["lead_saved"] = True
                context_data["post_capture"] = True
                if phone:
                    context_data["last_known_phone"] = phone
                if name:
                    context_data["last_known_name"] = name
                context_data["lead_data"] = {}
                context_data.pop("next_field", None)
                context_data.pop("validation_error", None)

            session.context_data = context_data
            if isinstance(context_data.get("intent_history"), list):
                context_data["intent_history"] = context_data["intent_history"][-10:]
            if isinstance(context_data.get("retrieved_chunks"), list):
                context_data["retrieved_chunks"] = context_data["retrieved_chunks"][-5:]
            if retrieved_chunks:
                context_data["retrieved_chunks"] = [
                    {"id": c.get("id"), "type": c.get("type"), "text": str(c.get("text", ""))[:500]}
                    for c in retrieved_chunks[-5:]
                ]
            context_data["retrieval_trace"] = {
                "trace_id": retrieval_trace_id,
                "scores": [float(s) for s in getattr(retrieval, "scores", [])[:5]] if retrieval else [],
            }
            await db.commit()

            already_notified = context_data.get("last_notified_phone") == phone
            if lead_just_captured and phone and name and not already_notified:
                delivery_id = None
                try:
                    from app.services.telegram import get_telegram_service
                    from app.core.encryption import decrypt_token
                    async with AsyncSessionLocal() as telegram_db:
                        integration = (await telegram_db.execute(select(TelegramIntegration).where(TelegramIntegration.client_id == client_id, TelegramIntegration.is_active.is_(True)))).scalars().first()
                    owner_chat_id = integration.owner_chat_id if integration else None
                    token = decrypt_token(integration.encrypted_bot_token) if integration and integration.encrypted_bot_token else None
                    if owner_chat_id and token:
                        delivery = NotificationDelivery(
                            client_id=client_id,
                            lead_id=lead_id,
                            session_id=session_id,
                            channel=NotificationChannel.telegram,
                            recipient=str(owner_chat_id),
                            template_id="telegram_lead_alert",
                            status=NotificationStatus.pending,
                            attempt=0,
                        )
                        async with AsyncSessionLocal() as notify_db:
                            notify_db.add(delivery)
                            await notify_db.flush()
                            delivery_id = delivery.id
                            await notify_db.commit()
                        telegram = get_telegram_service(token)
                        lead_message = captured_lead_data.get("requirement") or context_data.get("initial_query") or "User inquiry"
                        tag = "♻️ Existing Lead" if existing_lead else "🔥 New Lead"
                        text = (
                            f"{tag} ({str(context_data.get('lead_type', 'UNKNOWN')).upper()})\n\n"
                            f"👤 Name: {name}\n"
                            f"📞 Phone: {phone}\n"
                            f"🎯 Intent: {context_data.get('last_intent', 'unknown')}\n"
                            f"🎯 Requirement: {lead_message}\n"
                            f"📊 Score: {context_data.get('lead_score')}\n"
                        )
                        await telegram.send_text(chat_id=owner_chat_id, text=text)
                        async with AsyncSessionLocal() as notify_db:
                            persisted = await notify_db.get(NotificationDelivery, delivery_id)
                            if persisted is not None:
                                persisted.status = NotificationStatus.sent
                                persisted.attempt = (persisted.attempt or 0) + 1
                                await notify_db.commit()
                        context_data["last_notified_phone"] = phone
                        session.context_data = context_data
                        await db.commit()
                except Exception:
                    if delivery_id:
                        async with AsyncSessionLocal() as notify_db:
                            persisted = await notify_db.get(NotificationDelivery, delivery_id)
                            if persisted is not None:
                                persisted.status = NotificationStatus.failed
                                persisted.attempt = (persisted.attempt or 0) + 1
                                persisted.last_error = "telegram_notification_failed"
                                await notify_db.commit()
                    logger.exception("telegram_notification_failed")

            return ChatResponse(session_id=session_id, message=prepared_assistant, intent=final_intent, lead_fsm_state=session.lead_fsm_state, retrieved_chunk_ids=retrieved_chunk_ids, retrieval_trace_id=retrieval_trace_id, suggestions=_generate_suggestions_from_chunks([c.get("text", "") for c in retrieved_chunks]), is_lead_captured=lead_just_captured, lead_data=context_data.get("lead_data", {}))

    except Exception:
        await db.rollback()
        logger.exception("chat_failed")
        return ChatResponse(session_id=str(session_external_id), message=f"{client_name} can assist you further.", intent="general", lead_fsm_state=LeadFSMState.idle, retrieved_chunk_ids=[], retrieval_trace_id=None, suggestions=[])
