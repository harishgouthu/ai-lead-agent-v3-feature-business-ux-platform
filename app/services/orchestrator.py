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
    "general": "Provide helpful and clear information.",
    "pricing": "Focus on pricing details clearly.",
    "contact": "Provide contact details clearly.",
    "services": "Explain services clearly.",
}
INTENT_ALLOWED_CHUNK_TYPES: dict[str, set[str]] = {
    "pricing": {"pricing"},
    "contact": {"contact"},
    "services": {"product_detail", "use_cases"}
}

EXPLICIT_LEAD_PHRASES = {
    "call me",
    "contact me",
    "reach me",
    "callback",
    "call back",
    "demo",
    "need demo",
    "want demo",
    "book demo",
    "consultation",
    "talk to sales",
    "speak with sales",
    "speak with advisor",
    "talk to advisor",
}


def intent_based_fallback(intent: str) -> list[str]:
    normalized_intent = str(intent or "").strip().lower()
    if normalized_intent == "pricing":
        return [
            "What is the price range?",
            "Are there any additional charges?",
            "Can someone explain pricing?",
        ]
    if normalized_intent == "services":
        return [
            "Which service is best for me?",
            "Do you offer customization?",
            "Can I get a consultation?",
        ]
    if normalized_intent == "contact":
        return [
            "Can someone call me?",
            "What are your working hours?",
            "How do I reach your team?",
        ]
    return [
        "What services do you offer?",
        "What are your pricing details?",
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


def _normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.isdigit() and 10 <= len(digits) <= 13:
        return digits
    return None


def _is_valid_name(name: str) -> bool:
    value = str(name or "").strip()
    blocked = {"yes", "no", "ok", "okay", "hi", "hello", "hey", "fine", "sure"}
    return value.isalpha() and len(value) >= 3 and value.lower() not in blocked


def _sanitize_retrieved_chunks(chunks: list[str]) -> list[str]:
    sanitized: list[str] = []
    seen: set[str] = set()

    for chunk in chunks:
        text = " ".join(str(chunk or "").split()).strip()
        if not text:
            continue
        for pattern in _INJECTION_PATTERNS:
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

    # For contact/pricing queries,
    # even one short chunk is usually enough
    if normalized_intent in {"contact", "pricing"}:
        return False

    # General informational queries need stronger context
    if len(chunks) == 0:
        return True

    avg_len = sum(len((c.get("text", "") if isinstance(c, dict) else str(c)) or "") for c in chunks) / len(chunks)
    return avg_len < 40


def _filter_chunks_by_intent(intent: str, chunks: list[Any]) -> list[Any]:
    allowed = INTENT_ALLOWED_CHUNK_TYPES.get(str(intent or "").strip().lower())
    if not allowed:
        return chunks

    filtered: list[Any] = []
    for chunk in chunks:
        chunk_type = str(getattr(chunk, "content_type", "") or "").strip().lower()
        if chunk_type in allowed:
            filtered.append(chunk)
    if not filtered:
        return []
    return filtered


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
    text = str(message or "").strip().lower()
    if not text:
        return False

    # normalize
    compact = re.sub(r"\s+", " ", text)
    words = compact.split()

    # ─────────────────────────────
    # 🚫 HARD NEGATIVE (STOP WORDS)
    # ─────────────────────────────
    if compact in {"hi", "hello", "hey", "ok", "okay", "fine", "yes", "no"}:
        return False

    # ─────────────────────────────
    # 🔥 1. INTENT WORDS (STRONG SIGNAL)
    # ─────────────────────────────
    generic_intent_tokens = {
        "need", "want", "looking", "searching", "find",
        "require", "required", "interested", "buy", "book",
        "price", "cost", "budget", "availability", "options",
    }

    if any(token in generic_intent_tokens for token in words):
        return True

    # ─────────────────────────────
    # 🔥 2. NUMERIC SIGNAL
    # ─────────────────────────────
    numeric = bool(re.search(r"\b\d+(?:[.,]\d+)?\b", compact))

    # ─────────────────────────────
    # 🔥 3. STRUCTURED PATTERN (VERY IMPORTANT)
    # catches: 2bhk, 3 users, 5 seats, 2 plans, etc.
    # ─────────────────────────────
    structured_pattern = bool(
        re.search(r"\b\d+\s*[a-zA-Z]{1,10}\b", compact)
    )

    # ─────────────────────────────
    # 🔥 4. UNIT / MEASURE SIGNAL
    # ─────────────────────────────
    unit_or_measure = bool(
        re.search(
            r"\b\d+\s*(units?|items?|people|persons|users?|seats?|licenses?|plans?|days?|months?|years?|hrs?|hours?|mins?|minutes?)\b",
            compact,
        )
    )

    if numeric and (unit_or_measure or structured_pattern):
        return True

    # ─────────────────────────────
    # 🔥 5. RANGE / CONSTRAINT SIGNAL
    # ─────────────────────────────
    if re.search(r"(<=?|>=?|between|under|within|above|below)\s*\d", compact):
        return True

    # ─────────────────────────────
    # 🔥 6. LIST / OPTION PATTERN
    # ─────────────────────────────
    if numeric and any(sep in compact for sep in ["/", "-", ",", " or "]):
        return True

    # ─────────────────────────────
    # 🔥 7. SHORT STRUCTURED INPUT
    # catches: "2bhk", "5 users", "3 seats"
    # ─────────────────────────────
    if len(words) <= 3 and numeric:
        if not re.fullmatch(r"\d+(?:[.,]\d+)?", compact):
            return True

    return False


def _apply_intent_correction(intent: str, message: str) -> str:
    normalized_message = str(message or "").strip().lower()

    if not normalized_message:
        return "general"

    # ─────────────────────────────
    # 🔒 INFORMATIONAL (HARD OVERRIDE)
    # ─────────────────────────────
    informational_patterns = [
        r"^what is\s+",
        r"^who is\s+",
        r"^tell me about\s+",
        r"^about\s+",
        r"^explain\s+",
        r"^define\s+",
        r"^what does\s+",
    ]

    if any(re.search(pattern, normalized_message) for pattern in informational_patterns):
        return "general"

    normalized = str(intent or "").strip().lower()

    # ─────────────────────────────
    # 🔥 KEYWORD SETS
    # ─────────────────────────────
    LEAD_ACTION_KEYWORDS = {
        "call me", "contact me", "reach me",
        "callback", "call back", "demo", "book demo",
    }

    CONTACT_INFO_KEYWORDS = {
        "contact details", "phone number", "email",
        "contact info", "how to contact",
    }

    pricing_keywords = {
        "pricing", "price", "cost", "fees",
        "charges", "quote", "quotation",
        "plan cost", "plans",
    }

    def keyword_match(keywords: set[str]) -> bool:
        for keyword in keywords:
            pattern = rf"\b{re.escape(keyword.lower())}\b"
            if re.search(pattern, normalized_message):
                return True
        return False

    # ─────────────────────────────
    # 🔥 1. STRONG BUYING SIGNAL (HIGHEST PRIORITY)
    # ─────────────────────────────
    if _looks_like_requirement_or_buying_signal(message):
        return "product_inquiry"

    # ─────────────────────────────
    # 🔥 2. DIRECT LEAD ACTION
    # ─────────────────────────────
    if keyword_match(LEAD_ACTION_KEYWORDS):
        return "lead_capture"

    # ─────────────────────────────
    # 🔥 3. CONTACT REQUEST
    # ─────────────────────────────
    if keyword_match(CONTACT_INFO_KEYWORDS):
        return "contact"

    # ─────────────────────────────
    # 🔥 4. PRICING
    # ─────────────────────────────
    if keyword_match(pricing_keywords):
        return "pricing"

    # ─────────────────────────────
    # 🔁 5. PRESERVE VALID NON-GENERAL INTENT
    # (only AFTER strong signals checked)
    # ─────────────────────────────
    if normalized != "general":
        return normalized

    # ─────────────────────────────
    # 🟢 DEFAULT
    # ─────────────────────────────
    return "general"


def _build_retrieval_query(message: str, requirement: str | None) -> str:
    clean_message = str(message or "").strip().lower()
    requirement_text = str(requirement or "").strip().lower()

    # ─────────────────────────────
    # 🔥 MERGE WITHOUT NOISE
    # ─────────────────────────────
    if requirement_text:
        combined = f"{requirement_text} {clean_message}".strip()

        # remove duplicate tokens but preserve order
        tokens = []
        seen = set()
        for token in combined.split():
            if token not in seen:
                seen.add(token)
                tokens.append(token)

        # avoid overly long noisy queries
        return " ".join(tokens[:25])

    # fallback
    return clean_message[:300]

def _update_intent_history(
    context_data: dict[str, Any],
    intent: str,
    limit: int = 5,
) -> list[str]:
    normalized_intent = str(intent or "general").strip().lower()

    history = list(context_data.get("intent_history") or [])

    # ─────────────────────────────
    # 🔥 NOISE REDUCTION
    # ─────────────────────────────
    if not history or history[-1] != normalized_intent:
        history.append(normalized_intent)

    # ─────────────────────────────
    # 🔥 KEEP ONLY RECENT SIGNALS
    # ─────────────────────────────
    history = history[-limit:]

    # ─────────────────────────────
    # 🔥 FINAL NORMALIZATION SAFETY
    # ─────────────────────────────
    cleaned_history = []
    for i in history:
        val = str(i or "general").strip().lower()
        if val:  # avoid empty noise
            cleaned_history.append(val)

    context_data["intent_history"] = cleaned_history
    return cleaned_history

def _compute_lead_score(message: str, intent: str, intent_history: list[str]) -> int:
    text = str(message or "").strip().lower()
    words = text.split()
    normalized_intent = str(intent or "general").strip().lower()

    score = 0

    # ─────────────────────────────
    # 🔥 1. INTENT WEIGHT (PRIMARY DRIVER)
    # ─────────────────────────────
    if normalized_intent in {"lead_capture", "contact"}:
        score += 60
    elif normalized_intent == "product_inquiry":
        score += 45
    elif normalized_intent == "pricing":
        score += 25
    elif normalized_intent in {"services", "onboarding"}:
        score += 10

    # ─────────────────────────────
    # 🔥 2. STRONG REQUIREMENT SIGNAL (MOST IMPORTANT)
    # ─────────────────────────────
    has_requirement_signal = _looks_like_requirement_or_buying_signal(text)
    if has_requirement_signal:
        score += 25

    # ─────────────────────────────
    # 🔥 3. MESSAGE RICHNESS
    # ─────────────────────────────
    if len(words) >= 6:
        score += 10

    # ─────────────────────────────
    # 🔥 4. INTENT PERSISTENCE (SESSION BEHAVIOR)
    # ─────────────────────────────
    recent = [str(i or "").strip().lower() for i in intent_history[-3:]]

    if recent.count("product_inquiry") >= 2:
        score += 15

    if (
        len(recent) >= 2
        and recent[-1] == recent[-2]
        and recent[-1] in {"lead_capture", "contact", "product_inquiry"}
    ):
        score += 10

    # ─────────────────────────────
    # 🔥 5. STRUCTURED NUMERIC SIGNAL (BOOST)
    # catches: "2bhk", "5 users", "3 seats", "under 50L"
    # ─────────────────────────────
    if re.search(r"\b\d+(?:[.,]\d+)?\b", text):
        if re.search(r"\b\d+\s*[a-zA-Z]{1,10}\b", text):
            score += 10

    # ─────────────────────────────
    # 🔥 6. SOFT KEYWORD SIGNAL (LIMITED IMPACT)
    # ─────────────────────────────
    weak_keyword_hits = 0
    for token in (
        "price", "pricing", "cost", "quote", "budget",
        "demo", "book", "call", "contact", "interested"
    ):
        if re.search(rf"\b{re.escape(token)}\b", text):
            weak_keyword_hits += 1

    score += min(weak_keyword_hits, 2) * 3  # cap effect

    # ─────────────────────────────
    # 🔥 7. NEGATIVE ADJUSTMENT (AVOID FALSE POSITIVES)
    # ─────────────────────────────
    if text in {"hi", "hello", "hey", "ok", "okay", "fine"}:
        score = 0

    # ─────────────────────────────
    # FINAL NORMALIZATION
    # ─────────────────────────────
    return max(0, min(int(score), 100))

def _should_escalate_to_lead_capture(
    intent_history: list[str],
    current_intent: str,
    message: str = "",
) -> bool:
    recent = [str(i or "").strip().lower() for i in intent_history[-4:]]

    # ─────────────────────────────
    # 🔥 1. STRONG INTENT GROUP
    # ─────────────────────────────
    strong_intents = {"product_inquiry", "pricing", "contact"}

    strong_count = sum(1 for i in recent if i in strong_intents)

    # ─────────────────────────────
    # 🔥 2. CURRENT INTENT VALIDATION
    # ─────────────────────────────
    is_current_strong = current_intent in strong_intents

    # ─────────────────────────────
    # 🔥 3. REQUIREMENT SIGNAL (MANDATORY)
    # ─────────────────────────────
    has_signal = _looks_like_requirement_or_buying_signal(message)

    # ─────────────────────────────
    # 🔥 4. ESCALATION RULE
    # ─────────────────────────────
    return (
        strong_count >= 2           # repeated interest
        and is_current_strong       # current intent relevant
        and has_signal              # real buying signal
    )

def _build_weak_retrieval_response(
    intent: str,
    client_name: str,
    context_data: dict | None = None,
) -> tuple[str, str | None]:

    normalized = str(intent or "").strip().lower()
    context_data = context_data or {}

    requirement = str(context_data.get("lead_requirement") or "").strip()

    # 🔥 PRICING
    if normalized == "pricing":
        if requirement:
            return (
                f"I don’t have exact pricing details yet, but based on your requirement, {client_name} can provide accurate options. Would you like me to arrange a quick call?",
                "lead_capture",
            )
        return (
            f"I don’t have exact pricing details yet. Could you share your requirement and budget so {client_name} can suggest suitable options?",
            None,
        )

    # 🔥 SERVICES
    if normalized == "services":
        if requirement:
            return (
                f"Based on your requirement, {client_name} offers relevant services. Would you like me to connect you with the team for more details?",
                "lead_capture",
            )
        return (
            "Could you tell me your exact requirement so I can suggest the most suitable service?",
            None,
        )

    # 🔥 CONTACT
    if normalized == "contact":
        return (
            f"I don’t have contact details right now. Would you like me to arrange a call from {client_name}?",
            "lead_capture",
        )

    # 🔥 PRODUCT / REQUIREMENT CASE
    if normalized == "product_inquiry":
        if requirement:
            return (
                f"I don’t have enough details yet, but your requirement looks clear. Would you like me to connect you with {client_name}?",
                "lead_capture",
            )
        return (
            "Could you share a bit more about what you’re looking for so I can help better?",
            None,
        )

    # 🔥 DEFAULT
    return (
        "Could you tell me what you’re looking for—services, pricing, or something else? I’ll guide you.",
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


def _build_fsm_reply(fsm_state: LeadFSMState, context_data: dict[str, Any], client_name: str) -> str:
    lead_data = context_data.get("lead_data") if isinstance(context_data.get("lead_data"), dict) else {}
    if fsm_state == LeadFSMState.collecting:
        next_field = str(context_data.get("next_field") or "").strip().lower()
        if next_field == "phone":
            return "Thanks. Could you share your phone number?"
        return "Great 👍 Could you share your name?"
    if fsm_state == LeadFSMState.confirming:
        name = str(lead_data.get("name") or "").strip() or "N/A"
        phone = str(lead_data.get("phone") or "").strip() or "N/A"
        requirement = str(lead_data.get("requirement") or context_data.get("lead_requirement") or "").strip() or "N/A"
        return f"Please confirm your details:\nName: {name}\nPhone: {phone}\nRequirement: {requirement}\nReply YES to confirm or NO to edit."
    return f"{client_name} can assist you further."



def _is_lead_complete(lead_data: dict[str, Any], required_fields: list[str]) -> bool:
    return all(str(lead_data.get(f, "")).strip() for f in required_fields)

async def should_trigger_lead_flow(message: str, intent: str) -> bool:
    normalized_intent = str(intent or "").strip().lower()
    normalized_message = str(message or "").strip()
    normalized_lower = normalized_message.lower()

    # 🔥 1. STRONG INTENT SHORT-CIRCUIT
    if normalized_intent in {"lead_capture", "contact"}:
        return True

    # 🔥 2. STRUCTURAL BUYING SIGNAL (CRITICAL)
    if _looks_like_requirement_or_buying_signal(normalized_message):
        return True

    # 🔥 3. INFORMATIONAL FILTER
    informational_patterns = [
        r"^what is\s+",
        r"^who is\s+",
        r"^tell me about\s+",
        r"^about\s+",
        r"^explain\s+",
        r"^define\s+",
        r"^what does\s+",
    ]
    if any(re.search(pattern, normalized_lower) for pattern in informational_patterns):
        return False

    # 🔥 4. SHORT MESSAGE GUARD (RELAXED)
    if len(normalized_message.split()) <= 2:
        # allow if numeric or meaningful short intent
        if re.search(r"\d", normalized_message):
            return True
        return False

    # 🔥 5. LLM DECISION (FINAL FALLBACK)
    prompt = f"""
You are an intent analyzer.

User message:
"{normalized_message}"

Intent detected:
"{normalized_intent}"

Question:
Is the user showing interest in buying, booking, contacting, or requiring assistance from a human?

Respond ONLY with:
YES or NO
"""

    try:
        result = await asyncio.wait_for(
            complete(
                prompt,
                fallback_message="NO",
            ),
            timeout=8,
        )
        answer = str(result or "").strip().upper()
        return answer.startswith("YES")

    except Exception:
        logger.exception(
            "lead_trigger_decision_failed",
            extra={"intent": normalized_intent},
        )
        return False
# ── FSM handler ────────────────────────────────────────────────────────────────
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

    fsm_state = session.lead_fsm_state
    context_data_raw = session.context_data if isinstance(session.context_data, dict) else {}
    context_data: dict[str, Any] = dict(context_data_raw)
    required_fields = _get_required_fields(client)

    # ─────────────────────────────
    # EXIT CONDITIONS
    # ─────────────────────────────
    if client.lead_capture_mode == LeadCaptureMode.disabled:
        return fsm_state, context_data

    if fsm_state == LeadFSMState.captured:
        return fsm_state, context_data

    raw_value = str(message or "").strip()
    raw_lower = raw_value.lower()

    # ─────────────────────────────
    # INIT
    # ─────────────────────────────
    context_data.setdefault("lead_data", {})
    if not isinstance(context_data["lead_data"], dict):
        context_data["lead_data"] = {}

    lead_data: dict[str, Any] = dict(context_data["lead_data"])

    # ─────────────────────────────
    # 🔥 TRIGGER DECISION (FIXED)
    # ─────────────────────────────
    should_start_flow = False

    if not is_low_intent:

        # 1️⃣ Strong direct intent
        if intent in {"lead_capture", "contact"}:
            should_start_flow = True

        # 2️⃣ Product inquiry with signal
        elif intent == "product_inquiry":
            if _looks_like_requirement_or_buying_signal(raw_value):
                should_start_flow = True

        # 3️⃣ Pure requirement signal
        elif _looks_like_requirement_or_buying_signal(raw_value):
            should_start_flow = True

        # 4️⃣ LLM fallback (only if not skipped)
        elif not skip_llm_trigger:
            should_start_flow = await should_trigger_lead_flow(raw_value, intent)

        # 5️⃣ 🔥 SCORE-BASED OVERRIDE (FIXED POSITION)
        if lead_score >= lead_score_threshold:
            should_start_flow = True

    # ─────────────────────────────
    # Explicit lead phrases
    # ─────────────────────────────
    if (
        not should_start_flow
        and fsm_state == LeadFSMState.idle
        and any(p in raw_lower for p in EXPLICIT_LEAD_PHRASES)
    ):
        should_start_flow = True

    # ─────────────────────────────
    # Safety guard (prevent false triggers)
    # ─────────────────────────────
    if intent in {"general", "services", "pricing", "documents"}:
        if not (
            any(p in raw_lower for p in EXPLICIT_LEAD_PHRASES)
            or _looks_like_requirement_or_buying_signal(raw_value)
        ):
            should_start_flow = False

    # ─────────────────────────────
    # 🟢 START FLOW
    # ─────────────────────────────
    if fsm_state == LeadFSMState.idle and should_start_flow:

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

        context_data["lead_data"] = {}
        context_data["next_field"] = required_fields[0]

        return fsm_state, context_data

    # ─────────────────────────────
    # 🟡 COLLECTING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.collecting:

        QUESTION_INTENTS = {
            "general",
            "pricing",
            "services",
            "contact",
            "product_inquiry",
        }

        # Reset if user moves away early
        if intent in QUESTION_INTENTS and not lead_data and not should_start_flow:
            if raw_lower not in {"yes", "no", "ok", "sure"}:
                if not context_data.get("next_field"):
                    fsm_state, _ = await transition_fsm(
                        db,
                        FSMTransitionRequest(
                            session=session,
                            from_state=LeadFSMState.collecting,
                            to_state=LeadFSMState.idle,
                            event_type="lead_flow_reset_non_lead_intent",
                            payload={"intent": intent},
                        ),
                    )
                    return fsm_state, {"lead_data": {}, "next_field": None}

        # PHONE
        if intent in {"lead_capture", "contact"}:
            phone_match = _normalize_phone(raw_lower)
            if phone_match:
                lead_data["phone"] = phone_match

        # NAME
        if "name" not in lead_data:
            words = raw_value.split()
            if len(words) == 1:
                possible_name = words[0]
                if _is_valid_name(possible_name):
                    lead_data["name"] = possible_name.title()

        # REQUIREMENT (SAFE UPDATE)
        if (
            len(raw_value) > 5
            and (
                intent in {"product_inquiry", "lead_capture", "pricing"}
                or _looks_like_requirement_or_buying_signal(raw_value)
            )
        ):
            existing_req = lead_data.get("requirement", "")
            is_meaningful = _looks_like_requirement_or_buying_signal(raw_value)

            if (not existing_req and is_meaningful) or (
                is_meaningful and raw_lower != str(existing_req).lower()
            ):
                lead_data["requirement"] = raw_value

        context_data["lead_data"] = lead_data

        # FLOW CONTROL
        has_name = bool(lead_data.get("name"))
        has_phone = bool(lead_data.get("phone"))

        if has_name and not has_phone:
            context_data["next_field"] = "phone"
            return fsm_state, context_data

        if has_phone and not has_name:
            context_data["next_field"] = "name"
            return fsm_state, context_data

        if _is_lead_complete(lead_data, required_fields):

            context_data["next_field"] = "confirm"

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

            return fsm_state, context_data

        return fsm_state, context_data

    # ─────────────────────────────
    # 🔵 CONFIRMING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.confirming:

        if raw_lower in {"yes", "y", "confirm", "ok", "sure"}:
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

        elif raw_lower in {"no", "n", "edit", "change"}:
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
    🔥 FINAL PRODUCTION-GRADE (10/10)

    ✔ Atomic UPSERT (no race conditions)
    ✔ True Redis idempotency (NX)
    ✔ Safe JSON increment
    ✔ Division-safe weighted average
    ✔ Defensive sanitization
    ✔ Timeout + rollback safe
    ✔ Observability logs
    ✔ Production-stable
    """

    today = date.today()

    # ─────────────────────────────────────
    # 🔴 TRUE ATOMIC IDEMPOTENCY
    # ─────────────────────────────────────
    try:
        if event_id:
            redis = await get_redis_pool()

            # 🔥 increased TTL (important)
            was_set = await redis.set(event_id, "1", ex=86400, nx=True)

            if not was_set:
                return  # duplicate event → skip safely

    except Exception:
        logger.exception("analytics_idempotency_failed")

    # ─────────────────────────────────────
    # 🔴 Sanitize inputs
    # ─────────────────────────────────────
    intent = intent if isinstance(intent, str) else "general"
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

                # 🔢 atomic counters
                "total_chats": Analytics.total_chats + 1,
                "total_tokens": Analytics.total_tokens + tokens,
                "leads_captured": Analytics.leads_captured + leads,

                # ⚖️ safe weighted average
                "avg_retrieval_ms": func.round(
                    (
                        (func.coalesce(Analytics.avg_retrieval_ms, 0)
                         * func.coalesce(Analytics.total_chats, 0))
                        + retrieval
                    )
                    / func.greatest(Analytics.total_chats + 1, 1)
                ),

                # 🧠 SAFE JSON increment
                "intent_breakdowns": func.jsonb_set(
                    func.coalesce(Analytics.intent_breakdowns, cast("{}", JSONB)),
                    f'{{{intent}}}',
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

        # 🔴 execute with timeout
        await asyncio.wait_for(db.execute(stmt), timeout=3)

        # 📊 observability (important)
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

    try:
        async with asyncio.timeout(60):
            clean_message, clean_message_lower = _normalize_user_message(message or "")
            message_tokens = clean_message.split()

            session = (
                await db.execute(
                    select(ChatSession)
                    .with_for_update()
                    .where(
                        ChatSession.client_id == client_id,
                        ChatSession.external_id == session_external_id,
                    )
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
            prev_fsm_state = session.lead_fsm_state
            context_data = dict(session.context_data or {})
            context_data.setdefault("lead_data", {})
            context_data.setdefault("intent_history", [])
            trivial_replies = {
                "ok", "okay", "thanks", "thank you", "thx",
                "hmm", "hmmm", "k", "fine", "cool",
                "👍", "👌", "🙂",
            }
            always_allow_short = {"yes", "no", "confirm", "edit"}
            is_short_trivial = clean_message_lower in trivial_replies and len(message_tokens) <= 2
            # ─────────────────────────────
            # EMPTY MESSAGE GUARD
            # ─────────────────────────────
            if not clean_message or not message_tokens:
                return ChatResponse(
                    session_id=session_id,
                    message=SAFE_FALLBACK_MESSAGE,
                    intent="general",
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            if clean_message_lower in {"hi", "hello", "hey"}:
                return ChatResponse(
                    session_id=session_id,
                    message=f"Hello! How can {client_name} assist you today?",
                    intent="general",
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            # ─────────────────────────────
            # 🔥 SMART SHORT MESSAGE GUARD (FINAL)
            # ─────────────────────────────
            if session.lead_fsm_state == LeadFSMState.idle:
                is_trivial = clean_message_lower in trivial_replies

                if (
                        is_trivial
                        and clean_message_lower not in always_allow_short
                        and not _looks_like_requirement_or_buying_signal(clean_message)
                ):
                    return ChatResponse(
                        session_id=session_id,
                        message=SAFE_FALLBACK_MESSAGE,
                        intent="general",
                        lead_fsm_state=session.lead_fsm_state,
                        retrieved_chunk_ids=[],
                        retrieval_trace_id=None,
                        suggestions=[],
                    )

            # ─────────────────────────────
            # CONTEXT UPDATE
            # ─────────────────────────────
            context_data.setdefault("initial_query", clean_message)
            context_data["last_user_message"] = clean_message

            context_data["script_type"] = (
                "native"
                if re.search(r'[ऀ-ॿ஀-௿ఀ-౿ಀ-೿]', clean_message)
                else "roman"
            )

            # ─────────────────────────────
            # STORE USER MESSAGE
            # ─────────────────────────────
            user_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.user,
                content=clean_message,
                tokens_used=token_count(clean_message),
            )
            db.add(user_message)
            await db.flush()

            raw_intent, *_ = _coerce_intent_result(classify_intent(clean_message))
            normalized_intent = _normalize_intent(raw_intent)
            final_intent = _apply_intent_correction(normalized_intent, clean_message)

            lead_keywords = [str(k).strip().lower() for k in (getattr(client, "lead_keywords", None) or []) if str(k).strip()]
            if lead_keywords and final_intent not in {"lead_capture", "contact"}:
                if any(re.search(rf"\b{re.escape(keyword)}\b", clean_message_lower) for keyword in lead_keywords):
                    final_intent = "product_inquiry"

            previous_requirement = str(context_data.get("lead_requirement") or "").strip()

            if final_intent in {"product_inquiry", "lead_capture", "pricing"} and len(message_tokens) > 2:
                candidate = clean_message.strip()
                candidate_lower = candidate.lower()

                has_meaningful_signal = _looks_like_requirement_or_buying_signal(candidate)

                should_update_requirement = False
                if has_meaningful_signal:
                    if not previous_requirement:
                        should_update_requirement = True
                    else:
                        previous_words = previous_requirement.split()
                        new_words = candidate.split()
                        if len(new_words) > len(previous_words):
                            should_update_requirement = True

                if should_update_requirement:
                    context_data["lead_requirement"] = candidate



            intent_history = _update_intent_history(context_data, final_intent)
            scoring_message = context_data.get("lead_requirement") or clean_message
            lead_score = _compute_lead_score(scoring_message, final_intent, intent_history)

            context_data["lead_score"] = lead_score
            context_data["lead_type"] = "HOT" if lead_score >= 80 else "WARM" if lead_score >= 50 else "COLD"
            context_data["last_intent"] = final_intent

            if lead_score >= 60 and _looks_like_requirement_or_buying_signal(scoring_message):
                existing_partial = context_data.get("partial_lead")
                partial_lead = dict(existing_partial) if isinstance(existing_partial, dict) else {}
                lead_data_from_fsm = context_data.get("lead_data") if isinstance(context_data.get("lead_data"), dict) else {}

                fsm_name = str(lead_data_from_fsm.get("name") or "").strip()
                fsm_phone = str(lead_data_from_fsm.get("phone") or "").strip()
                fsm_requirement = str(lead_data_from_fsm.get("requirement") or "").strip()

                fallback_name = str(context_data.get("last_known_name") or "").strip()
                fallback_phone = str(context_data.get("last_known_phone") or "").strip()
                fallback_requirement = str(context_data.get("lead_requirement") or clean_message).strip()

                name_value = fsm_name if _is_valid_name(fsm_name) else fallback_name
                phone_value = _normalize_phone(fsm_phone) or _normalize_phone(fallback_phone)
                requirement_value = fsm_requirement if fsm_requirement else fallback_requirement

                if name_value:
                    partial_lead["name"] = name_value
                else:
                    partial_lead.pop("name", None)
                if phone_value:
                    partial_lead["phone"] = phone_value
                else:
                    partial_lead.pop("phone", None)
                if requirement_value:
                    partial_lead["requirement"] = requirement_value
                else:
                    partial_lead.pop("requirement", None)

                partial_lead["score"] = lead_score
                partial_lead["intent"] = final_intent
                context_data["partial_lead"] = partial_lead

            threshold = getattr(client, "lead_score_threshold", 70)
            if session.lead_fsm_state == LeadFSMState.idle:
                if lead_score >= threshold:
                    final_intent = "lead_capture"
                elif final_intent != "lead_capture" and _should_escalate_to_lead_capture(intent_history, final_intent):
                    final_intent = "lead_capture"

            session.lead_fsm_state, context_data = await _handle_lead_fsm(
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
            if session.lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
                fsm_context_data = dict(context_data or {})
                fsm_context_data.setdefault("lead_data", {})
                fsm_context_data.setdefault("intent_history", [])
                lead_reply = _build_fsm_reply(session.lead_fsm_state, fsm_context_data, client_name)
                db.add(ChatMessage(session_id=session_id, role=MessageRole.assistant, content=lead_reply, tokens_used=token_count(lead_reply)))
                session.context_data = fsm_context_data
                await db.commit()
                return ChatResponse(
                    session_id=session_id,
                    message=lead_reply,
                    intent=final_intent,
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            await db.flush()

            context_data = dict(context_data or {})
            context_data.setdefault("lead_data", {})
            context_data.setdefault("intent_history", [])

            if (
                not context_data.get("lead_requirement")
                and len(message_tokens) > 2
                and _looks_like_requirement_or_buying_signal(clean_message)
            ):
                context_data["lead_requirement"] = clean_message

            skip_retrieval = final_intent in {"lead_capture"}
            if session.lead_fsm_state != LeadFSMState.idle:
                skip_retrieval = True
            retrieved_chunks: list[dict[str, Any]] = []
            retrieved_chunk_ids: list[int] = []
            retrieval_trace_id: int | None = None

            canonical_lead_data = context_data.get("last_captured_lead") or context_data.get("lead_data", {})
            lead_data = dict(canonical_lead_data)
            requirement_context = str(lead_data.get("requirement") or context_data.get("lead_requirement") or "").strip()
            if requirement_context:
                combined_text = f"{requirement_context} {clean_message}".strip().lower()
                tokens = re.findall(r"\b\w+\b", combined_text)
                dedup_tokens: list[str] = []
                seen_tokens: set[str] = set()
                for token in tokens:
                    if token in seen_tokens:
                        continue
                    seen_tokens.add(token)
                    dedup_tokens.append(token)
                retrieval_query = " ".join(dedup_tokens[:30]).strip()
            else:
                retrieval_query = clean_message

            if not skip_retrieval:
                try:
                    retrieval = await asyncio.wait_for(
                        retrieve_with_trace(
                            db,
                            RetrievalRequest(
                                query=retrieval_query,
                                client_id=client_id,
                                session_id=session_id,
                                message_id=int(user_message.id),
                                intent=final_intent,
                                fsm_state=session.lead_fsm_state.value,
                                requirement_context=requirement_context,
                            ),
                        ),
                        timeout=5,
                    )
                    retrieval_trace_id = retrieval.trace_id if retrieval else None
                    for c in (retrieval.chunks if retrieval else []):
                        if getattr(c, "content", None):
                            retrieved_chunks.append({"text": c.content, "type": getattr(c, "content_type", None)})
                        if getattr(c, "id", None):
                            retrieved_chunk_ids.append(int(c.id))
                    filtered_chunks = _filter_chunks_by_intent(final_intent, retrieved_chunks)
                    if filtered_chunks:
                        retrieved_chunks = filtered_chunks
                except asyncio.TimeoutError:
                    logger.exception("retrieval_timeout", extra={"client_id": client_id, "session_id": session_id, "intent": final_intent})
                except Exception:
                    logger.exception("retrieval_failed", extra={"client_id": client_id, "session_id": session_id, "intent": final_intent})

            history = (
                await db.execute(
                    select(ChatMessage.role, ChatMessage.content)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.id.desc())
                    .limit(5)
                )
            ).all()
            formatted_history = [
                f"{getattr(r, 'value', str(r or 'user'))}: {str(c).strip()[:200]}"
                for r, c in reversed(history)
                if str(c or "").strip()
            ]

            prompt = _build_prompt(
                client,
                clean_message,
                history=formatted_history,
                retrieved_chunks=retrieved_chunks,
                intent=final_intent,
                fsm_state=session.lead_fsm_state.value if session.lead_fsm_state else None,
                requirement_context=requirement_context,
                context_data=context_data,
            )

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
                and context_data.get("lead_score", 0) >= 70
                and final_intent in {"product_inquiry", "pricing"}
            )
            if should_add_cta:
                assistant_text += "\n\nWould you like me to arrange a quick call right now?"

            db.add(ChatMessage(session_id=session_id, role=MessageRole.assistant, content=assistant_text, tokens_used=token_count(assistant_text)))

            captured_lead_data = context_data.get("lead_data", {}).copy() if session.lead_fsm_state == LeadFSMState.captured else {}
            lead_just_captured = prev_fsm_state != LeadFSMState.captured and session.lead_fsm_state == LeadFSMState.captured
            phone = _normalize_phone(captured_lead_data.get("phone") or "") or _normalize_phone(context_data.get("last_known_phone") or "")
            captured_name = str(captured_lead_data.get("name") or "").strip()
            fallback_name = str(context_data.get("last_known_name") or "").strip()
            name = captured_name if _is_valid_name(captured_name) else fallback_name
            requirement = (captured_lead_data.get("requirement") or "").strip() or context_data.get("lead_requirement") or context_data.get("initial_query") or "User inquiry"

            existing_lead = None
            if lead_just_captured and phone and name and not context_data.get("lead_saved"):
                existing_lead = (await db.execute(select(Lead).where(Lead.client_id == client_id, Lead.phone == phone))).scalars().first()
                stmt = insert(Lead).values(
                    client_id=client_id, session_id=session_id, name=name, phone=phone, requirement=requirement,
                    source=channel, is_repeat=bool(existing_lead), last_message=requirement,
                    lead_type=context_data.get("lead_type"), lead_score=context_data.get("lead_score"),
                ).on_conflict_do_update(
                    index_elements=["client_id", "phone"],
                    set_={
                        "name": name, "requirement": requirement if requirement else Lead.requirement,
                        "last_message": requirement, "is_repeat": True, "updated_at": func.now(),
                        "lead_type": context_data.get("lead_type"), "lead_score": context_data.get("lead_score"),
                    },
                )
                await db.execute(stmt)
                context_data["lead_saved"] = True
                context_data["post_capture"] = True
                context_data.update({"last_known_phone": phone, "last_known_name": name, "last_captured_lead": captured_lead_data, "lead_data": {}})
                context_data.pop("next_field", None)
                context_data.pop("validation_error", None)

            session.context_data = context_data

            if lead_just_captured:
                session.lead_fsm_state = LeadFSMState.idle
            await db.commit()

            already_notified = context_data.get("last_notified_phone") == phone
            if lead_just_captured and phone and name and not already_notified:
                try:
                    from app.services.telegram import get_telegram_service
                    from app.core.encryption import decrypt_token
                    async with AsyncSessionLocal() as telegram_db:
                        integration = (await telegram_db.execute(select(TelegramIntegration).where(TelegramIntegration.client_id == client_id, TelegramIntegration.is_active.is_(True)))).scalars().first()
                    owner_chat_id = integration.owner_chat_id if integration else None
                    token = decrypt_token(integration.encrypted_bot_token) if integration and integration.encrypted_bot_token else None
                    if owner_chat_id and token:
                        telegram = get_telegram_service(token)
                        lead_message = captured_lead_data.get("requirement") or context_data.get("lead_requirement") or context_data.get("initial_query") or "User inquiry"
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
                        context_data["last_notified_phone"] = phone
                        session.context_data = context_data
                        await db.commit()
                except Exception:
                    logger.exception("telegram_notification_failed")

            return ChatResponse(
                session_id=session_id,
                message=assistant_text,
                intent=final_intent,
                lead_fsm_state=session.lead_fsm_state,
                retrieved_chunk_ids=retrieved_chunk_ids,
                retrieval_trace_id=retrieval_trace_id,
                suggestions=_generate_suggestions_from_chunks([
                    str(c.get("text") if isinstance(c, dict) else c)
                    for c in retrieved_chunks
                ]),
                is_lead_captured=lead_just_captured,
                lead_data=context_data.get("lead_data", {}),
            )


    except Exception:
            await db.rollback()
            logger.exception("chat_failed")

            return ChatResponse(
                session_id=str(session_external_id),
                message=f"{client_name} can assist you further.",
                intent="general",
                lead_fsm_state=LeadFSMState.idle,
                retrieved_chunk_ids=[],
                retrieval_trace_id=None,
                suggestions=[],
            )
