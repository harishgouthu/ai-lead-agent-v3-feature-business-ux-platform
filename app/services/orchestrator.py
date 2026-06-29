from __future__ import annotations

import asyncio
import logging
import re
from datetime import date
from typing import Any
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.business_template_runtime import BusinessTemplateRuntimeService
from app.services.llm_router import llm_router
from app.services.chat_flow.exceptions import FlowValidationError
from app.services.chat_flow.flow_engine import FlowEngine
from app.services.chat_flow.flow_resolver import FlowResolver
from app.services.chat_flow.flow_session_service import FlowSessionService
# from app.agents.intent import IntentResult, classify_intent
from app.services.intent.classifier import (
    semantic_classify_intent,
    IntentResult,
    initialize_intent_embeddings,
)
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
    TelegramIntegration, LeadType,
)
from app.db.session import AsyncSessionLocal
from app.schemas.chat import ChatResponse
from app.services.chat_helpers import (
    sanitize_text,
)
from app.services.fsm import FSMTransitionRequest, transition_fsm
from app.services.lead_fsm.policies import EXPLICIT_LEAD_PHRASES
from app.services.llm import token_count
from app.services.orchestration.helpers.fsm_keys import FSM_TRANSLATIONS
from app.services.orchestration.helpers.fsm_translations import _fsm_text, _safe_format, should_detect_language
from app.services.orchestration.helpers.language_detector import detect_language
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

#
# def _build_fsm_assistant_response(client_name: str, fsm_state: LeadFSMState, context_data: dict[str, Any]) -> str | None:
#     retry_count = int(context_data.get("retry_count", 0) or 0)
#     validation_error = str(context_data.get("validation_error") or "")
#     if fsm_state == LeadFSMState.collecting:
#         lead_data = dict(context_data.get("lead_data") or {})
#         has_name = bool(str(lead_data.get("name", "")).strip())
#         has_phone = bool(str(lead_data.get("phone", "")).strip())
#
#         if has_name and not has_phone:
#             return f"Thanks {lead_data['name']}, please share your phone number so {client_name} can contact you."
#         if has_phone and not has_name:
#             return "Thanks! Could you share your name so I can complete your request?"
#
#         next_field = str(context_data.get("next_field") or "name").lower()
#         if next_field == "phone":
#             if validation_error == "invalid_phone" and retry_count >= 2:
#                 return "Please send a valid phone number with country code if applicable (digits only)."
#             return "Could you share your phone number?"
#         if next_field == "name":
#             if validation_error == "invalid_name" and retry_count >= 2:
#                 return "Please share only your name (letters only)."
#             return "Could you share your name and phone number?"
#
#     if fsm_state == LeadFSMState.confirming:
#         if context_data.get("next_field") == "reuse_confirmation":
#             lead_data = context_data.get("lead_data", {})
#
#             return (
#                 "We already have your details:\n\n"
#                 f"Name: {lead_data.get('name') or '-'}\n"
#                 f"Phone: {lead_data.get('phone') or '-'}\n\n"
#                 "Reply YES to continue with same details\n"
#                 "or reply NEW to enter new details."
#             )
#         lead_data = dict(context_data.get("lead_data") or {})
#         summary_bits = []
#         if lead_data.get("name"):
#             summary_bits.append(f"Name: {lead_data['name']}")
#         if lead_data.get("phone"):
#             summary_bits.append(f"Phone: {lead_data['phone']}")
#         details = "\n".join(f"- {bit}" for bit in summary_bits) or "- Name and phone captured"
#         suffix = "\nReply YES to confirm or NO to update."
#         if validation_error == "confirm_unclear" and retry_count >= 2:
#             suffix = "\nPlease reply only YES or NO."
#         return f"Please confirm these details:\n{details}{suffix}"
#
#     return None



# =========================================================
# FSM RESPONSE BUILDER
# Production-grade multilingual FSM response generator
# =========================================================

def _build_fsm_assistant_response(
    client_name: str,
    fsm_state,
    context_data: dict[str, Any],
) -> str | None:

    # -----------------------------------------------------
    # Runtime safety
    # -----------------------------------------------------
    DEFAULT_LANGUAGE = "en"
    context_data = dict(context_data or {})

    # -----------------------------------------------------
    # Normalize language
    # -----------------------------------------------------

    # -----------------------------------------------------
    # Normalize language
    # -----------------------------------------------------

    language = str(
        context_data.get("conversation_language")
        or context_data.get("user_language")
        or DEFAULT_LANGUAGE
    ).strip().lower()

    logger.info(
        "FSM_RESPONSE_LANGUAGE",
        extra={
            "language": language,
            "conversation_language": context_data.get("conversation_language"),
            "user_language": context_data.get("user_language"),
            "script_type": context_data.get("script_type"),
        },
    )

    # -----------------------------------------------------
    # Normalize script type
    # -----------------------------------------------------

    script_type = str(
        context_data.get("script_type")
        or "native"
    ).strip().lower()

    # -----------------------------------------------------
    # Retry / validation state
    # -----------------------------------------------------

    retry_count = int(
        context_data.get("retry_count", 0) or 0
    )

    validation_error = str(
        context_data.get("validation_error") or ""
    ).strip().lower()

    # -----------------------------------------------------
    # Lead data safety
    # -----------------------------------------------------

    lead_data = dict(
        context_data.get("lead_data") or {}
    )

    name = str(
        lead_data.get("name") or ""
    ).strip()

    phone = str(
        lead_data.get("phone") or ""
    ).strip()

    has_name = bool(name)
    has_phone = bool(phone)

    # -----------------------------------------------------
    # FSM state normalization
    # -----------------------------------------------------

    normalized_state = str(
        fsm_state or ""
    ).strip().lower()

    # =====================================================
    # COLLECTING STATE
    # =====================================================

    if normalized_state.endswith("collecting"):

        # -------------------------------------------------
        # Restart after rejection
        # -------------------------------------------------

        if context_data.get(
                "restart_after_rejection"
        ):
            logger.info(
                "RESTART_FLAG_TRIGGERED"
            )

            return _fsm_text(
                "restart_after_rejection",
                language,
            )

        # -------------------------------------------------
        # Name exists → ask phone
        # -------------------------------------------------

        if has_name and not has_phone:

            return _safe_format(
                _fsm_text(
                    "phone_after_name",
                    language,
                ),
                name=name,
                client_name=client_name,
            )

        # -------------------------------------------------
        # Phone exists → ask name
        # -------------------------------------------------

        if has_phone and not has_name:

            return _fsm_text(
                "name_after_phone",
                language,
            )

        # -------------------------------------------------
        # Determine next field
        # -------------------------------------------------

        next_field = str(
            context_data.get("next_field")
            or "name"
        ).strip().lower()

        # -------------------------------------------------
        # Ask phone
        # -------------------------------------------------

        if next_field == "phone":

            if (
                validation_error == "invalid_phone"
                and retry_count >= 2
            ):

                return _fsm_text(
                    "invalid_phone",
                    language,
                )

            return _fsm_text(
                "ask_phone",
                language,
            )

        # -------------------------------------------------
        # Ask name
        # -------------------------------------------------

        if next_field == "name":

            if (
                validation_error == "invalid_name"
                and retry_count >= 2
            ):

                return _fsm_text(
                    "invalid_name",
                    language,
                )

            return _fsm_text(
                "ask_name",
                language,
            )

    # =====================================================
    # CONFIRMING STATE
    # =====================================================

    if normalized_state.endswith("confirming"):

        # -------------------------------------------------
        # Reuse confirmation flow
        # -------------------------------------------------

        if (
            str(
                context_data.get("next_field")
                or ""
            ).strip().lower()
            == "reuse_confirmation"
        ):

            return (
                _fsm_text(
                    "reuse_details_header",
                    language,
                )
                + "\n\n"
                + f"{_fsm_text('field_name', language)}: "
                + f"{name or '-'}\n"
                + f"{_fsm_text('field_phone', language)}: "
                + f"{phone or '-'}\n\n"
                + _fsm_text(
                    "reuse_confirmation",
                    language,
                )
            )

        # -------------------------------------------------
        # Build confirmation summary
        # -------------------------------------------------

        summary_bits: list[str] = []

        if has_name:

            summary_bits.append(
                f"{_fsm_text('field_name', language)}: {name}"
            )

        if has_phone:

            summary_bits.append(
                f"{_fsm_text('field_phone', language)}: {phone}"
            )

        details = (
            "\n".join(
                f"- {bit}"
                for bit in summary_bits
            )
            or _fsm_text(
                "details_captured",
                language,
            )
        )

        # -------------------------------------------------
        # Confirmation retry logic
        # -------------------------------------------------

        if (
            validation_error == "confirm_unclear"
            and retry_count >= 2
        ):

            suffix = _fsm_text(
                "confirm_retry",
                language,
            )

        else:

            suffix = _fsm_text(
                "confirm_suffix",
                language,
            )

        # -------------------------------------------------
        # Final confirmation message
        # -------------------------------------------------

        return (
            _fsm_text(
                "confirm_details",
                language,
            )
            + "\n"
            + details
            + "\n"
            + suffix
        )

    # =====================================================
    # UNKNOWN STATE SAFETY
    # =====================================================

    logger.warning(
        "Unhandled FSM state encountered: %s",
        normalized_state,
    )

    # =====================================================
    # FINAL FALLBACK
    # =====================================================

    return _fsm_text(
        "fallback",
        language,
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
        "product_inquiry",
        "contact",
    }


def _build_retrieval_first_answer(client_name: str, retrieved_chunks: list[Any]) -> str:
    bullets = []
    for chunk in retrieved_chunks[:3]:
        chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
        c = " ".join(str(chunk_text).split())[:400].rstrip()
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
    """
    Generic, multi-tenant heuristic layer to recover misclassified
    requirement-style user messages.
    """
    text = str(message or "").strip().lower()
    if not text:
        return False

    compact = re.sub(r"\s+", " ", text)
    words = compact.split()

    requirement_terms = {
        "need", "needs", "looking", "searching", "find", "want", "require",
        "required", "budget", "within", "under", "between", "range", "for",
        "plan", "option", "options", "quote", "pricing", "price", "cost",
        "book", "buy", "purchase", "interested", "availability",
    }
    if any(token in requirement_terms for token in words):
        return True

    numeric_signal = bool(re.search(r"\b\d+(?:[.,]\d+)?\b", compact))
    structured_signal = bool(re.search(r"\b\d+\s*[a-zA-Z]{1,8}\b", compact))
    constraint_signal = bool(re.search(r"(<=?|>=?|between|under|within)\s*\d", compact))
    list_like_signal = any(sep in compact for sep in ["/", "-", " in "])

    return numeric_signal and (structured_signal or constraint_signal or list_like_signal)


def _apply_intent_correction(intent: str, message: str) -> str:
    """
    Final safer intent correction layer

    Fixes:
    - avoids substring false positives
      example:
        'callback later' -> should NOT trigger contact
        'pricingmodel' -> should NOT trigger pricing

    - preserves valid classifier outputs
    - recovers missed product inquiry signals
    """

    normalized_message = str(message or "").strip().lower()

    if not normalized_message:
        return "general"
    informational_patterns = [
        r"^what is\s+",
        r"^who is\s+",
        r"^tell me about\s+",
        r"^about\s+",
        r"^explain\s+",
    ]

    if any(re.search(pattern, normalized_message) for pattern in informational_patterns):
        return "general"

    LEAD_ACTION_KEYWORDS = {
        "call me",
        "contact me",
        "reach me",
        "callback",
        "call back",
        "demo",
        "book demo",
    }

    CONTACT_INFO_KEYWORDS = {
        "contact details",
        "phone number",
        "email",
        "contact info",
        "how to contact",
    }

    pricing_keywords = {
        "pricing",
        "price",
        "cost",
        "fees",
        "charges",
        "quote",
        "quotation",
        "plan cost",
        "plans",
    }

    def keyword_match(keywords: set[str]) -> bool:
        for keyword in keywords:
            pattern = rf"\b{re.escape(keyword.lower())}\b"
            if re.search(pattern, normalized_message):
                return True
        return False

    if keyword_match(LEAD_ACTION_KEYWORDS):
        return "lead_capture"

    if keyword_match(CONTACT_INFO_KEYWORDS):
        # Don't override if user is actually describing a requirement
        if not _looks_like_requirement_or_buying_signal(message):
            return "contact"

    # Pricing override
    if keyword_match(pricing_keywords):
        return "pricing"

    normalized = str(intent or "").strip().lower()

    # Preserve already useful intents
    if normalized != "general":
        return normalized

    # Recover missed product inquiries
    # Recover missed product inquiries
    if (
            _looks_like_requirement_or_buying_signal(message)
            and len(normalized_message.split()) >= 4
    ):
        return "product_inquiry"

    return "general"
def _build_retrieval_query(
    message: str,
    requirement: str | None,
) -> str:
    """
    Build retrieval query.

    Rules:
    - Short follow-up questions should use only the current message.
    - Requirement context should only be added for descriptive queries.
    - Avoid polluting retrieval with lead-capture data.
    """

    clean_message = str(
        message or ""
    ).strip()

    requirement_text = str(
        requirement or ""
    ).strip()

    if not clean_message:
        return ""

    #
    # Short follow-up questions
    #
    # Examples:
    #   which regions
    #   pricing
    #   contact details
    #   documents required
    #   where available
    #
    # Use only current message.
    #
    if len(clean_message.split()) <= 5:
        return clean_message

    #
    # No requirement available
    #
    if not requirement_text:
        return clean_message

    #
    # Long descriptive query
    #
    return (
        f"{requirement_text} "
        f"{clean_message}"
    ).strip()



def _update_intent_history(context_data: dict[str, Any], intent: str, limit: int = 5) -> list[str]:
    history = list(context_data.get("intent_history") or [])
    history.append(str(intent or "general"))
    history = [str(i or "general") for i in history[-limit:]]
    context_data["intent_history"] = history
    return history


def _compute_lead_score(message: str, intent: str, intent_history: list[str]) -> int:
    text = str(message or "").lower()
    score = 0
    if intent in {"lead_capture", "contact"}:
        score += 60
    if intent == "product_inquiry":
        score += 35
    if any(k in text for k in ["price", "pricing", "cost", "quote", "budget"]):
        score += 20
    if any(k in text for k in ["buy", "book", "demo", "call me", "contact me", "interested"]):
        score += 25
    if len(text.split()) >= 8:
        score += 10
    if len(intent_history) >= 2 and intent_history[-1] == intent_history[-2] == "product_inquiry":
        score += 15
    return min(score, 100)


def _should_escalate_to_lead_capture(intent_history: list[str], current_intent: str) -> bool:
    recent = [str(i or "").lower() for i in intent_history[-3:]]
    repeated_interest = recent.count("product_inquiry") >= 2
    return repeated_interest and current_intent in {"product_inquiry", "pricing", "services"}


def _build_weak_retrieval_response(intent: str, client_name: str) -> tuple[str, str | None]:
    normalized = str(intent or "").lower()
    if normalized == "pricing":
        return (
            f"I don’t have exact pricing in context yet. Please share your requirement and budget so {client_name} can provide accurate pricing options.",
            None,
        )
    if normalized == "services":
        return (
            "I don’t have enough service context yet. Please share your exact requirement so I can recommend the right service.",
            None,
        )
    if normalized == "contact":
        return (
            "I don’t have contact details in context right now.",
            None,
        )
    return (
        "Could you clarify what you need help with (services, pricing, or contact)?",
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
    """
    🔥 FINAL PRODUCTION PROMPT ENGINE (LANGUAGE + SCRIPT AWARE)

    ✔ FSM safe
    ✔ RAG optimized
    ✔ Multilingual
    ✔ Script-aware (native vs roman)
    ✔ Conversion-focused
    """

    # ─────────────────────────────
    # 🌐 LANGUAGE + SCRIPT CONTROL (🔥 FINAL FIX)
    # ─────────────────────────────
    language = (
            (context_data or {}).get("conversation_language")
            or (context_data or {}).get("user_language")
            or "auto")

    script_type = (
            (context_data or {}).get("script_type")
            or "auto")

    language_instruction = f"""
    CRITICAL LANGUAGE RULE

    Detected Language: {language}
    Detected Script Type: {script_type}

    HIGHEST PRIORITY RULE:

    Use ONLY the detected language and script
    for the final response.

    These settings override:

    - conversation history
    - previous assistant messages
    - retrieved documents
    - retrieved chunks
    - requirement context
    - lead information
    - stored session data

    Ignore the language used in those sources.

    SCRIPT RULES:

    - native -> native script
    - roman -> roman script

    Never change script style.

    Do not perform your own language detection.
    Language and script have already been determined by the system.

    FINAL OUTPUT RULE:

    Generate the response only in:

    Language = {language}
    Script Type = {script_type}
    """

    # ─────────────────────────────
    # 🧠 SALES BEHAVIOR
    # ─────────────────────────────
    sales_instruction = """
You are a smart sales assistant.

Your goals:
- Understand user intent clearly
- Provide helpful, accurate information
- Guide user toward next step (pricing, demo, contact)
- Encourage action when user shows interest

Rules:
- Do NOT be pushy
- Be conversational and helpful
- If user shows strong interest → suggest next step naturally
- If unclear → ask a short clarifying question
"""

    # ─────────────────────────────
    # 🔴 NORMALIZE INPUT
    # ─────────────────────────────
    intent_hint = INTENT_PROMPT_HINTS.get(intent, INTENT_PROMPT_HINTS["general"])
    safe_message = sanitize_text(str(message or ""), max_len=2000)

    # ─────────────────────────────
    # 🔥 FSM CONTROL
    # ─────────────────────────────
    flow_control = ""

    if fsm_state == "collecting":
        flow_control = """
You are in LEAD COLLECTION mode.

STRICT RULES:
- Ask ONLY for missing field
- Do NOT provide extra information
- Keep response very short
"""


    elif fsm_state == "confirming":

        if (

                context_data

                and context_data.get("next_field") == "reuse_confirmation"

        ):

            flow_control = """

    You are in EXISTING LEAD RECONFIRMATION mode.


    STRICT RULES:

    - Show existing details

    - Ask only YES or NEW

    - Do NOT ask extra questions

    - Keep response very short

    """


        else:

            flow_control = """

    You are in CONFIRMATION mode.


    STRICT RULES:

    - Show collected details

    - Ask YES/NO

    - Do NOT add extra explanation

    """

    elif intent == "lead_capture":
        flow_control = """
You are in LEAD QUALIFICATION mode.

- Ask helpful questions
- Understand requirement clearly
- Do NOT push aggressively
"""

    # ─────────────────────────────
    # 🎯 INTENT FOCUS
    # ─────────────────────────────
    intent_focus = ""

    if intent == "general":
        intent_focus = "Give overview only. Avoid pricing/contact unless asked."

    elif intent == "pricing":
        intent_focus = "Provide clear pricing with numbers and bullet points."

    elif intent == "contact":
        intent_focus = "Provide only contact details (phone, email, hours)."

    elif intent == "product_inquiry":
        if requirement_context:
            intent_focus = """
Use requirement to suggest best options.
Include pricing if available.
Avoid repeating questions.
"""
        else:
            intent_focus = """
Ask minimal clarifying questions.
Help user explore options naturally.
"""

    elif intent == "services":
        intent_focus = "Explain services clearly."

    elif intent == "documents":
        intent_focus = "List required documents clearly."

    # ─────────────────────────────
    # 🧠 HISTORY
    # ─────────────────────────────
    history_text = "\n".join(history[-5:]) if history else "No prior conversation."

    # ─────────────────────────────
    # 📦 REQUIREMENT
    # ─────────────────────────────
    requirement_context = str(requirement_context or "").strip()
    if len(requirement_context) > 200:
        requirement_context = requirement_context[:200] + "..."

    # ─────────────────────────────
    # 📚 CONTEXT CHUNKS
    # ─────────────────────────────
    formatted_chunks = []

    for chunk in retrieved_chunks[:6]:
        if isinstance(chunk, dict):
            text = str(chunk.get("text", "")).strip()
        else:
            text = str(chunk).strip()

        if text:
            formatted_chunks.append(text[:500])

    chunks_text = "\n\n".join(formatted_chunks) if formatted_chunks else "No relevant data found."

    # ─────────────────────────────
    # ⚠️ RULES
    # ─────────────────────────────
    rules = """
    - Use only provided context
    - Do NOT hallucinate
    - If info missing → say "I don't have that information"
    - Keep response clear and structured
    - Prefer bullet points when useful
    - During FSM flow, NEVER ask unrelated questions
    - NEVER restart collection unless explicitly requested
    """

    # ─────────────────────────────
    # 🔥 FINAL PROMPT
    # ─────────────────────────────
    prompt = f"""
You are an AI assistant for {client.name}.

{language_instruction}

{sales_instruction}

{flow_control}

Instruction: {intent_hint}
{intent_focus}

===== CONTEXT =====
{chunks_text}

===== HISTORY =====
{history_text}

===== REQUIREMENT =====
{requirement_context or "None"}

===== RULES =====
{rules}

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




def _is_lead_complete(lead_data: dict[str, Any], required_fields: list[str]) -> bool:
    return all(str(lead_data.get(f, "")).strip() for f in required_fields)



async def should_trigger_lead_flow(client: Client,message: str, intent: str) -> bool:
    """
    Hybrid lead trigger:
      1) deterministic intent fast-path
      2) short-message guard
      3) LLM only when needed
    """
    normalized_intent = str(intent or "").strip().lower()
    normalized_message = str(message or "").strip()
    normalized_lower = normalized_message.lower()

    # Prevent informational/company-definition queries
    INFORMATIONAL_PATTERNS = [
        # company/info queries
        r"^what is\s+",
        r"^who is\s+",
        r"^tell me about\s+",
        r"^about\s+",
        r"^explain\s+",
        r"^define\s+",
        r"^what does\s+",

        # pricing info queries
        # pricing info queries
        r"^pricing.*",
        r"^price.*",
        r"^cost.*",
        r"^plans?.*",
        r".*pricing.*",

        # services/info queries
        r"^services$",
        r"^services offered$",
        r"^features$",
        r"^products$",

        # documentation queries
        r"^documents$",
        r"^documentation$",
        r"^faq$",
        r"^support$",
    ]

    if any(re.search(pattern, normalized_lower) for pattern in INFORMATIONAL_PATTERNS):
        logger.info(
            "lead_trigger_blocked_information_query",
            extra={
                "user_message": normalized_message,
                "intent": normalized_intent
            }
        )
        return False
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
    if any(phrase in normalized_lower for phrase in EXPLICIT_LEAD_PHRASES):
        logger.info(
            "lead_trigger_explicit_signal",
            extra={"user_message": normalized_message}
        )
        return True

    if normalized_intent == "lead_capture":
        logger.info(
            "lead_trigger_decision",
            extra={"decision": True, "reason": "intent_fast_path", "intent": normalized_intent},
        )
        return True

    if len(normalized_message.split()) <= 2 and normalized_intent not in {"lead_capture", "contact"}:
        logger.info(
            "lead_trigger_decision",
            extra={"decision": False, "reason": "short_message_guard", "intent": normalized_intent},
        )
        return False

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
            llm_router.complete(
                client=client,
                prompt=prompt,
                fallback_message="NO",
            ),
            timeout=8,
        )
        answer = str(result or "").strip().upper()
        if answer.startswith("YES"):
            logger.info(
                "lead_trigger_decision",
                extra={"decision": True, "reason": "llm_yes", "intent": normalized_intent},
            )
            return True
        if answer.startswith("NO"):
            logger.info(
                "lead_trigger_decision",
                extra={"decision": False, "reason": "llm_no", "intent": normalized_intent},
            )
            return False

        logger.warning(
            "lead_trigger_decision_unparseable",
            extra={"intent": normalized_intent, "raw_answer": answer[:40]},
        )
        return False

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
    is_low_intent: bool = False,
    skip_llm_trigger: bool = False,
) -> tuple[LeadFSMState, dict[str, Any]]:

    fsm_state = session.lead_fsm_state
    context_data_raw = session.context_data if isinstance(session.context_data, dict) else {}
    context_data: dict[str, Any] = dict(context_data_raw)
    context_data.setdefault(
        "conversation_language",
        context_data.get("user_language", "auto")
    )

    context_data.setdefault(
        "script_type",
        "native"
    )
    required_fields = _get_required_fields(client)

    if client.lead_capture_mode == LeadCaptureMode.disabled:
        return fsm_state, context_data

    raw_value = str(message or "").strip()

    if fsm_state == LeadFSMState.captured:

        if any(
                phrase in raw_value.lower()
                for phrase in EXPLICIT_LEAD_PHRASES
        ):

            # existing_lead = dict(
            #     context_data.get("lead_data", {})
            # )
            existing_lead = dict(
                context_data.get("last_captured_lead", {})
            )

            # if existing details available
            if (
                    existing_lead.get("name")
                    and existing_lead.get("phone")
            ):
                context_data["callback_requested"] = True

                context_data["reconfirm_existing_lead"] = True

                context_data["next_field"] = "reuse_confirmation"

                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.captured,
                        to_state=LeadFSMState.confirming,
                        event_type="lead_reconfirmation_started",
                    ),
                )

                return fsm_state, context_data

            # fallback if old details missing
            context_data["lead_data"] = {}
            context_data["next_field"] = "name"

            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.captured,
                    to_state=LeadFSMState.collecting,
                    event_type="lead_reopened",
                ),
            )

            return fsm_state, context_data
        return fsm_state, context_data



    # ─────────────────────────────
    # 🔥 INIT
    # ─────────────────────────────
    context_data.setdefault("lead_data", {})
    if not isinstance(context_data["lead_data"], dict):
        logger.warning("fsm_lead_data_corruption_detected", extra={"session_id": str(session.id)})
        context_data["lead_data"] = {}
    lead_data: dict[str, Any] = dict(context_data["lead_data"])
    retry_count = int(context_data.get("retry_count", 0) or 0)

    should_start_flow = False
    lead_trigger_source = "fallback"
    llm_skipped_reason = None
    if not is_low_intent:
        if intent == "lead_capture":
            should_start_flow = True
            lead_trigger_source = "intent"
            llm_skipped_reason = "intent"

        elif intent == "contact":
            should_start_flow = False
            lead_trigger_source = "contact_info_intent"
            llm_skipped_reason = "contact_info_intent"

        elif len(raw_value.split()) <= 2 and intent not in {"lead_capture", "contact"}:
            should_start_flow = False
            lead_trigger_source = "short_message_guard"
            llm_skipped_reason = "intent"
        elif intent == "product_inquiry":

            if any(
                    phrase in raw_value.lower()
                    for phrase in EXPLICIT_LEAD_PHRASES
            ):
                should_start_flow = True
                lead_trigger_source = "explicit_callback"
            else:
                should_start_flow = False
                lead_trigger_source = "product_first_flow"
        elif skip_llm_trigger:
            should_start_flow = False
            lead_trigger_source = "noise_guard"
            llm_skipped_reason = "intent"
        else:
            should_start_flow = await should_trigger_lead_flow( client, raw_value, intent)
            lead_trigger_source = "llm"
    else:
        llm_skipped_reason = "intent"


    if (
            not should_start_flow
            and fsm_state == LeadFSMState.idle
            and any(phrase in raw_value.lower() for phrase in EXPLICIT_LEAD_PHRASES)
    ):
        should_start_flow = True
        lead_trigger_source = "fallback"

    logger.info(
        "fsm_lead_trigger_evaluated",
        extra={
            "session_id": str(session.id),
            "intent": intent,
            "is_low_intent": is_low_intent,
            "should_start_flow": should_start_flow,
            "lead_trigger_source": lead_trigger_source,
            "llm_skipped_reason": llm_skipped_reason,
        },
    )
    # ─────────────────────────────
    # 🟢 START FLOW
    # ─────────────────────────────
    # Final safety guard: do not start lead flow for informational intents unless explicit lead phrase exists
    if intent in {"general", "services", "pricing", "documents"}:
        if not any(p in raw_value.lower() for p in EXPLICIT_LEAD_PHRASES):
            should_start_flow = False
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
        logger.info(
            "fsm_transition",
            extra={"session_id": str(session.id), "from_state": "idle", "to_state": "collecting", "event": "lead_flow_started"},
        )

        context_data["lead_data"] = {}
        context_data["next_field"] = required_fields[0]
        return fsm_state, context_data

    # ─────────────────────────────
    # 🟡 COLLECTING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.collecting:

        if context_data.get("restart_after_rejection"):

            if raw_value.strip():
                context_data.pop(
                    "restart_after_rejection",
                    None,
                )

        # ─────────────────────────
        # 🔥 MULTI-FIELD EXTRACTION
        # ─────────────────────────

        text = raw_value.lower()

        # phone
        phone_match = _normalize_phone(text)
        if phone_match:
            lead_data["phone"] = phone_match

        # name
        # name
        if "name" not in lead_data:

            INVALID_NAME_PATTERNS = [
                r"^what is\s+",
                r"^who is\s+",
                r"^tell me about\s+",
                r"^about\s+",
                r"^explain\s+",
                r"^price",
                r"^pricing",
                r"^services",
                r"^contact",
            ]

            def is_valid_name(value: str) -> bool:
                val = value.lower().strip()

                if any(re.search(p, val) for p in INVALID_NAME_PATTERNS):
                    return False

                if any(char.isdigit() for char in val):
                    return False

                if len(val.split()) > 4:
                    return False

                return True


            name_match = re.search(
                r"(?:my name is|i am|this is|నా పేరు|என் பெயர்|मेरा नाम|naa peru|en peyar)\s+([\w\-' ]{2,50})",
                raw_value,
                flags=re.IGNORECASE | re.UNICODE,
            )

            if name_match:
                extracted_name = name_match.group(1).strip(" .,!?")

                if extracted_name and is_valid_name(extracted_name):
                    lead_data["name"] = extracted_name.title()


            else:

                words = raw_value.split()

                # Handle: "hareesh 9912897433"

                if len(words) >= 1:

                    possible_name = words[0]

                    logger.info(

                        "NAME_DEBUG | "

                        f"raw_value={raw_value!r} | "

                        f"possible_name={possible_name!r} | "

                        f"has_digit={any(ch.isdigit() for ch in possible_name)} | "

                        f"is_valid_name={is_valid_name(possible_name)} | "

                        f"is_phone={bool(_normalize_phone(possible_name))}"

                    )

                    if (

                            len(possible_name) > 2

                            and not any(ch.isdigit() for ch in possible_name)

                            and is_valid_name(possible_name)

                            and not _normalize_phone(possible_name)

                    ):
                        lead_data["name"] = possible_name.title()

                        logger.info(

                            "NAME_CAPTURED | "

                            f"name={lead_data['name']!r}"

                        )
        # requirement
        if (
                not context_data.get("flow_type")
                and len(raw_value.strip()) > 5
                and (
                intent in {"product_inquiry", "lead_capture", "pricing"}
                or _looks_like_requirement_or_buying_signal(raw_value)
        )
        ):
            lead_data["requirement"] = raw_value

        context_data["lead_data"] = lead_data
        logger.info(
            "FSM_COLLECTING_STATE | "
            f"raw_value={raw_value!r} | "
            f"intent={intent!r} | "
            f"lead_data={lead_data!r} | "
            f"next_field={context_data.get('next_field')!r} | "
            f"restart_after_rejection={context_data.get('restart_after_rejection')!r}"
        )



        # 🔥 ONLY reset if no data collected AND bot is not actively waiting for a field
        QUESTION_INTENTS = {
            "general",
            "pricing",
            "services",
            "contact",
            "product_inquiry",
            "clarification",
        }

        if (
                intent in QUESTION_INTENTS
                and not lead_data
                and not should_start_flow
                and not context_data.get("next_field")
        ):
            if fsm_state != LeadFSMState.idle:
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

            return fsm_state, {
                "lead_data": {},
                "next_field": None,
            }


        has_name = bool(str(lead_data.get("name", "")).strip())
        has_phone = bool(str(lead_data.get("phone", "")).strip())
        if has_name and not has_phone:
            context_data["next_field"] = "phone"
            context_data["retry_count"] = retry_count
            return fsm_state, context_data
        if has_phone and not has_name:
            context_data["next_field"] = "name"
            context_data["retry_count"] = retry_count
            return fsm_state, context_data

        # ─────────────────────────
        # 🔥 AUTO COMPLETE
        # ─────────────────────────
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
            logger.info(
                "fsm_transition",
                extra={"session_id": str(session.id), "from_state": "collecting", "to_state": "confirming", "event": "all_fields_collected"},
            )
            context_data["retry_count"] = 0
            return fsm_state, context_data

        # ─────────────────────────
        # 🔁 NORMAL FIELD FLOW
        # ─────────────────────────

        next_field = context_data.get("next_field") or required_fields[0]
        value = raw_value

        # VALIDATION
        if next_field == "phone":
            value = _normalize_phone(raw_value) or ""
            if not value:
                context_data["validation_error"] = "invalid_phone"
                retry_count += 1
                context_data["retry_count"] = retry_count
                if retry_count > 3:
                    logger.warning("fsm_retry_limit_reached", extra={"session_id": str(session.id), "state": fsm_state.value})
                    context_data["retry_count"] = 0
                    context_data["next_field"] = required_fields[0]
                    context_data["lead_data"] = {}
                    fsm_state, _ = await transition_fsm(
                        db,
                        FSMTransitionRequest(
                            session=session,
                            from_state=LeadFSMState.collecting,
                            to_state=LeadFSMState.idle,
                            event_type="lead_flow_reset_retry_limit",
                            payload={"field": "phone"},
                        ),
                    )
                    return fsm_state, context_data
                return fsm_state, context_data

        elif next_field == "name":
            value = raw_value.strip().title()

            INVALID_NAME_PATTERNS = [
                r"^what is\s+",
                r"^who is\s+",
                r"^tell me about\s+",
                r"^about\s+",
                r"^pricing",
                r"^services",
                r"^contact",
                r"^explain",
            ]

            if (
                    len(value) < 2
                    or any(
                re.search(pattern, raw_value.lower())
                for pattern in INVALID_NAME_PATTERNS
            )
                    or any(char.isdigit() for char in raw_value)
            ):
                context_data["validation_error"] = "invalid_name"
                retry_count += 1
                context_data["retry_count"] = retry_count

                if retry_count > 3:
                    logger.warning(
                        "fsm_retry_limit_reached",
                        extra={
                            "session_id": str(session.id),
                            "state": fsm_state.value
                        }
                    )

                    context_data["retry_count"] = 0
                    context_data["next_field"] = required_fields[0]
                    context_data["lead_data"] = {}

                    fsm_state, _ = await transition_fsm(
                        db,
                        FSMTransitionRequest(
                            session=session,
                            from_state=LeadFSMState.collecting,
                            to_state=LeadFSMState.idle,
                            event_type="lead_flow_reset_retry_limit",
                            payload={"field": "name"},
                        ),
                    )

                    return fsm_state, context_data

                return fsm_state, context_data
        context_data.pop("validation_error", None)
        context_data["retry_count"] = 0

        lead_data[next_field] = value
        context_data["lead_data"] = lead_data

        try:
            idx = required_fields.index(next_field)
        except ValueError:
            idx = -1

        next_index = idx + 1

        if next_index < len(required_fields):
            context_data["next_field"] = required_fields[next_index]
            return fsm_state, context_data

        # move to confirm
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
        logger.info(
            "fsm_transition",
            extra={"session_id": str(session.id), "from_state": "collecting", "to_state": "confirming", "event": "all_fields_collected"},
        )
        context_data["retry_count"] = 0
        return fsm_state, context_data

    # ─────────────────────────────
    # 🔵 CONFIRMING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.confirming:

        confirm = raw_value.lower()
        intent_result = await semantic_classify_intent(raw_value)
        confirm_intent = intent_result.intent
        if context_data.get("next_field") == "reuse_confirmation":

            if confirm_intent == "affirmative":

                context_data["lead_recaptured"] = True
                # 🔥 IMPORTANT
                context_data["update_existing_lead"] = True

                context_data["new_lead_source"] = "existing_reconfirmation"

                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.confirming,
                        to_state=LeadFSMState.captured,
                        event_type="existing_lead_reconfirmed",
                    ),
                )

                return fsm_state, context_data

            # user wants new details
            elif (
                    confirm_intent == "negative"
                    or confirm in {
                        "new",
                        "change",
                        "update",
                        "edit",
                    }
            ):
                context_data["force_new_lead"] = True

                context_data["lead_data"] = {}

                context_data["next_field"] = "name"

                context_data["retry_count"] = 0

                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.confirming,
                        to_state=LeadFSMState.collecting,
                        event_type="collect_new_lead_details",
                    ),
                )

                return fsm_state, context_data

        if confirm_intent == "affirmative":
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
            logger.info(
                "fsm_transition",
                extra={"session_id": str(session.id), "from_state": "confirming", "to_state": "captured", "event": "lead_confirmed"},
            )
            return fsm_state, context_data


        elif (

                confirm_intent == "negative"

                or confirm in {"edit", "change"}

        ):
            context_data["lead_data"] = {}
            context_data["next_field"] = required_fields[0]
            context_data["restart_after_rejection"] = True

            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.confirming,
                    to_state=LeadFSMState.collecting,
                    event_type="lead_declined",
                ),
            )
            logger.info(
                "fsm_transition",
                extra={"session_id": str(session.id), "from_state": "confirming", "to_state": "collecting", "event": "lead_declined"},
            )
            return fsm_state, context_data

        context_data["validation_error"] = "confirm_unclear"
        retry_count += 1
        context_data["retry_count"] = retry_count
        if retry_count > 3:
            logger.warning("fsm_confirm_retry_limit_reached", extra={"session_id": str(session.id)})
            context_data["lead_data"] = {}
            context_data["next_field"] = required_fields[0]
            context_data["retry_count"] = 0
            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.confirming,
                    to_state=LeadFSMState.collecting,
                    event_type="lead_confirm_retry_reset",
                ),
            )
            return fsm_state, context_data
        return fsm_state, context_data

    # ─────────────────────────────
    # ⚠️ SAFE RESET
    # ─────────────────────────────
    return fsm_state, context_data
# ── Analytics ──────────────────────────────────────────────────────────────────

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


MENU_TRIGGER_WORDS = {
    # English
    "hi",
    "hello",
    "hey",
    "start",
    "menu",

    # Telugu
    "హాయ్",
    "హలో",
    "నమస్తే",
    "నమస్కారం",
    "మెను",
    "మెనూ",
    "ప్రారంభించు",
    "స్టార్ట్",

    # Hindi
    "हाय",
    "हेलो",
    "नमस्ते",
    "शुरू",
    "स्टार्ट",
    "मेनू",

    # Tamil
    "வணக்கம்",
    "ஹலோ",
    "ஸ்டார்ட்",
    "மெனு",

    # Kannada
    "ನಮಸ್ಕಾರ",
    "ಹಲೋ",
    "ಮೆನು",

    # Malayalam
    "നമസ്കാരം",
    "ഹലോ",
    "മെനു",
}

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
    logger.warning(
        "DEBUG_DEPLOY_VERSION_V1"
    )
    client_name = str(getattr(client, "name", "") or "Our team")

    try:
        async with asyncio.timeout(60):

            clean_message, clean_message_lower = _normalize_user_message(message or "")


            if not clean_message.strip():
                return ChatResponse(
                    session_id=str(session_external_id),
                    message=SAFE_FALLBACK_MESSAGE,
                    intent="general",
                    lead_fsm_state=LeadFSMState.idle,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )
            # ---------------------------------------------------------
            # Resolve Runtime Business Template
            # ---------------------------------------------------------

            business_template = await BusinessTemplateRuntimeService.resolve(
                db=db,
                client_id=client.id,
            )

            if business_template is None:
                raise ValueError(
                    f"No BusinessTemplate configured for client '{client.id}'."
                )
            # ---------------- SESSION ----------------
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
                    context_data={"initial_query": clean_message},  # ✅ ADD THIS
                )
                db.add(session)
                await db.flush()
            session_id = str(session.id)
            # 🔥 SINGLE SOURCE OF TRUTH
            context_data = dict(session.context_data or {})

            existing_lang = context_data.get(
                "conversation_language"
            )

            # ─────────────────────────────
            # 🌐 LANGUAGE (LLM-FIRST)
            # ─────────────────────────────
            detected_lang = None

            # If we already have a language, keep it (stable conversations)
            # Always detect current message language
            try:

                if should_detect_language(clean_message):
                    current_lang = detect_language(clean_message)
                else:
                    current_lang = existing_lang or "auto"

            except Exception:
                current_lang = "auto"

            # Prefer current message language when detected
            if current_lang and current_lang != "auto":
                detected_lang = current_lang
            else:
                detected_lang = existing_lang or "auto"

            # 🔥 ALWAYS FALLBACK TO AUTO (never force English)
            if not detected_lang:
                detected_lang = "auto"
            logger.info(
                "LANGUAGE_STATE",
                extra={
                    "user_message": clean_message,
                    "existing_lang": existing_lang,
                    "detected_lang": detected_lang,
                    "conversation_language": context_data.get(
                        "conversation_language"
                    ),
                    "user_language": context_data.get(
                        "user_language"
                    ),
                },
            )

            # if "user_language" not in context_data:
            #     context_data["user_language"] = detected_lang
            #
            # if "conversation_language" not in context_data:
            #     context_data["conversation_language"] = detected_lang
            context_data.setdefault(
                "user_language",
                detected_lang,
            )

            context_data.setdefault(
                "conversation_language",
                detected_lang,
            )

            # Optional language switching
            try:

                if should_detect_language(clean_message):
                    new_lang = detect_language(clean_message)
                else:
                    new_lang = None

                if (
                        new_lang
                        and new_lang != "auto"
                        and new_lang != context_data.get("user_language")
                ):
                    old_lang = context_data.get("user_language")

                    context_data["user_language"] = new_lang
                    context_data["conversation_language"] = new_lang

                    logger.info(
                        "LANGUAGE_SWITCH",
                        extra={
                            "old_language": old_lang,
                            "new_language": new_lang,
                            "user_message": clean_message,
                        },
                    )

            except Exception:
                pass

            # ─────────────────────────────
            # 🔥 SCRIPT DETECTION (NEW)
            # ─────────────────────────────

            def detect_script_type(text: str) -> str:

                native_patterns = [
                    r'[\u0C00-\u0C7F]',  # Telugu
                    r'[\u0B80-\u0BFF]',  # Tamil
                    r'[\u0900-\u097F]',  # Hindi / Marathi
                    r'[\u0C80-\u0CFF]',  # Kannada
                    r'[\u0D00-\u0D7F]',  # Malayalam
                    r'[\u0980-\u09FF]',  # Bengali
                    r'[\u0A80-\u0AFF]',  # Gujarati
                    r'[\u0A00-\u0A7F]',  # Punjabi (Gurmukhi)
                ]

                for pattern in native_patterns:
                    if re.search(pattern, text):
                        return "native"

                return "roman"

            context_data["script_type"] = detect_script_type(clean_message)
            # Native script messages should override old conversation language
            if context_data["script_type"] == "native":

                try:
                    native_lang = detect_language(clean_message)

                    if native_lang and native_lang != "auto":
                        context_data["user_language"] = native_lang
                        context_data["conversation_language"] = native_lang

                        logger.info(
                            "LANGUAGE_OVERRIDE_NATIVE_SCRIPT",
                            extra={
                                "native_lang": native_lang,
                            },
                        )

                except Exception:
                    pass
            # ─────────────────────────────
            # 🔥 SAVE CONTEXT
            # ─────────────────────────────
            session.context_data = context_data

            # ensure initial_query always exists
            if isinstance(session.context_data, dict):
                session.context_data.setdefault("initial_query", clean_message)

            prev_fsm_state = session.lead_fsm_state

            user_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.user,
                content=clean_message,
                tokens_used=token_count(clean_message),
            )
            db.add(user_message)
            await db.flush()
            logger.info(
                "chat_user_message_persisted",
                extra={"client_id": client_id, "session_id": session_id, "message_id": int(user_message.id)},
            )
            # ---------------- FLOW SESSION CHECK ----------------

            active_flow = await FlowSessionService.get_active_flow_session(
                db=db,
                session_id=session_id,
            )
            logger.warning(
                "ACTIVE_FLOW_DEBUG",
                extra={
                    "session_id": session_id,
                    "active_flow": bool(active_flow),
                    "flow_session_id": (
                        str(active_flow.id)
                        if active_flow else None
                    ),
                    "current_step": (
                        active_flow.current_step
                        if active_flow else None
                    ),
                    "user_message": clean_message,
                },
            )

            normalized_message = clean_message

            for action in client.quick_actions or []:

                if not isinstance(action, dict):
                    continue

                value = action.get("value")

                translations = (
                    action.get(
                        "translations",
                        {}
                    )
                )

                valid_values = {
                    str(value).lower()
                }

                valid_values.update(
                    str(v).lower()
                    for v in translations.values()
                )

                if (
                        clean_message_lower
                        in valid_values
                ):
                    logger.warning(
                        "QUICK_ACTION_MATCHED",
                        extra={
                            "incoming_message": clean_message,
                            "canonical_value": value,
                            "translations": translations,
                        },
                    )

                    normalized_message = value
                    break
            # ------------------------------------------------
            # GREETING GUARD
            # ------------------------------------------------

            if clean_message_lower in {
                trigger.lower()
                for trigger in MENU_TRIGGER_WORDS
            }:

                if active_flow:
                    await FlowSessionService.cancel_flow_session(
                        db=db,
                        flow_session=active_flow,
                    )

                    await db.flush()

                    db.expire(active_flow)

                    active_flow = None

                logger.warning(
                    "SHOW_CLIENT_QUICK_ACTIONS",
                    extra={
                        "session_id": session_id,
                        "client_id": client_id,
                        "quick_actions": client.quick_actions,
                    },
                )

                language = context_data.get(
                    "conversation_language",
                    "en",
                )

                greeting_key = (
                    f"greeting_{business_template.business_category.value}"
                )

                if greeting_key not in FSM_TRANSLATIONS:
                    greeting_key = "greeting_custom"

                greeting_message = _safe_format(
                    _fsm_text(
                        greeting_key,
                        language,
                    ),
                    business_name=client.name,
                )

                await db.commit()

                return ChatResponse(
                    session_id=session_id,

                    message=greeting_message,

                    intent="greeting",

                    lead_fsm_state=session.lead_fsm_state,

                    retrieved_chunk_ids=[],

                    retrieval_trace_id=None,

                    suggestions=FlowEngine._get_quick_actions(
                        client.quick_actions or [],
                        language,
                    ),

                    is_lead_captured=False,

                    lead_data={},
                )
            logger.warning(
                "FLOW_INPUT_DEBUG",
                extra={
                    "channel": str(channel),
                    "clean_message": clean_message,
                    "normalized_message": normalized_message,
                    "language": context_data.get(
                        "conversation_language"
                    ),
                },
            )
            flow_match = await FlowResolver.resolve_flow(
                db=db,
                client=client,
                business_template_id=business_template.id,
                message=normalized_message,
                quick_action=normalized_message,
            )

            # ------------------------------------------------
            # AUTO FLOW SWITCH                  FIX 2: added "keyword"
            # ------------------------------------------------
            if (
                    active_flow
                    and flow_match.flow
                    and flow_match.match_type in {"quick_action", "keyword"}  # ← FIX 2
                    and flow_match.flow.id != active_flow.flow_template_id
            ):
                logger.warning(
                    "FLOW_AUTO_SWITCH",
                    extra={
                        "old_flow_id": active_flow.flow_template_id,
                        "new_flow_id": flow_match.flow.id,
                        "user_message": clean_message,
                    },
                )
                await FlowSessionService.cancel_flow_session(
                    db=db,
                    flow_session=active_flow,
                )
                await db.flush()  # ← FIX 2 (flush after cancel)
                db.expire(active_flow)
                active_flow = None


            if active_flow:
                logger.warning(
                    "FLOW_PROCESS_START",
                    extra={
                        "flow_session_id": active_flow.id,
                        "current_step": active_flow.current_step,
                        "answer": clean_message,
                    },
                )
                try:
                    flow_result = await FlowEngine.process_answer(
                        db=db,
                        flow_session=active_flow,
                        answer=clean_message,
                    )
                    logger.warning(
                        "FLOW_PROCESS_SUCCESS",
                        extra={
                            "flow_session_id": active_flow.id,
                            "current_step": active_flow.current_step,
                            "next_message": flow_result.response.message,
                            "options": flow_result.response.options,
                        },
                    )

                except FlowValidationError:  # ← FIX 3
                    current_step_raw = active_flow.flow_template.steps[active_flow.current_step]
                    step_obj = FlowEngine._build_flow_step(current_step_raw)
                    step_options = await FlowEngine._get_step_options(
                        db=db,
                        client_id=client_id,
                        step=step_obj,
                        language=context_data.get(
                            "conversation_language",
                            "en",
                        ),
                    )
                    return ChatResponse(
                        session_id=session_id,
                        message=FlowEngine._get_question_text(
                            step_obj,
                            context_data.get(
                                "conversation_language",
                                "en",
                            ),
                        ),
                        intent="guided_flow",
                        lead_fsm_state=session.lead_fsm_state,
                        retrieved_chunk_ids=[],
                        retrieval_trace_id=None,
                        suggestions=step_options,
                        is_lead_captured=False,
                        lead_data={},
                    )

                except Exception as exc:
                    logger.exception(
                        "FLOW_PROCESS_FAILED",
                        extra={
                            "flow_session_id": active_flow.id,
                            "current_step": active_flow.current_step,
                            "answer": clean_message,
                            "error": str(exc),
                        },
                    )
                    raise

                # ------------------------------------------------
                # FLOW COMPLETED
                # ------------------------------------------------
                if flow_result.response.flow_completed:
                    context_data["flow_type"] = (
                        active_flow.flow_template.flow_name
                    )
                    context_data["qualification_data"] = (
                        flow_result.collected_data
                    )
                    context_data["conversation_mode"] = "guided"

                    collected = flow_result.collected_data or {}
                    summary_parts = []
                    for key, value in collected.items():
                        if value is None:
                            continue
                        summary_parts.append(
                            f"{key.replace('_', ' ').title()}: {value}"
                        )
                    requirement_summary = ", ".join(summary_parts)

                    context_data["lead_requirement"] = (
                            requirement_summary
                            or context_data.get("lead_requirement")
                            or clean_message
                    )
                    session.context_data = context_data
                    await db.flush()

                    if flow_result.response.trigger_lead_capture:
                        session.lead_fsm_state = LeadFSMState.collecting
                        lead_data = dict(context_data.get("lead_data") or {})
                        lead_data["requirement"] = requirement_summary
                        context_data["lead_data"] = lead_data
                        context_data["next_field"] = "name"
                        lead_data["flow_type"] = context_data["flow_type"]
                        lead_data["qualification_data"] = (
                            context_data["qualification_data"]
                        )
                        session.context_data = context_data
                        await db.flush()
                        language = context_data.get("conversation_language", "en")
                        message = _fsm_text("ask_name", language)
                        return ChatResponse(
                            session_id=session_id,
                            message=message,
                            intent="lead_capture",
                            lead_fsm_state=session.lead_fsm_state,
                            retrieved_chunk_ids=[],
                            retrieval_trace_id=None,
                            suggestions=[],
                            is_lead_captured=False,
                            lead_data={},
                        )

                # ------------------------------------------------
                # NORMAL FLOW RESPONSE
                # ------------------------------------------------
                return ChatResponse(
                    session_id=session_id,
                    message=flow_result.response.message,
                    intent="guided_flow",
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=
                    flow_result.response.metadata.get(
                        "retrieved_chunk_ids",
                        []
                    ),

                    retrieval_trace_id=
                    flow_result.response.metadata.get(
                        "retrieval_trace_id"
                    ),
                    suggestions=flow_result.response.options,
                    is_lead_captured=False,
                    lead_data={},
                )

            # ---------------- FLOW RESOLUTION ----------------
            if flow_match.flow:
                logger.warning(
                    "FLOW_START_REQUEST",
                    extra={
                        "flow_name": flow_match.flow.flow_name,
                        "match_type": flow_match.match_type,
                        "session_id": session_id,
                    },
                )

                # ------------------------------------------------      ← FIX 4
                # CANCEL ANY LINGERING FLOW BEFORE STARTING NEW        ← FIX 4
                # ------------------------------------------------      ← FIX 4
                lingering = await FlowSessionService.get_active_flow_session(  # ← FIX 4
                    db=db,  # ← FIX 4
                    session_id=session_id,  # ← FIX 4
                )  # ← FIX 4
                if lingering:  # ← FIX 4
                    await FlowSessionService.cancel_flow_session(  # ← FIX 4
                        db=db,  # ← FIX 4
                        flow_session=lingering,  # ← FIX 4
                    )  # ← FIX 4
                    await db.flush()  # ← FIX 4
                    db.expire(lingering)

                flow_response = await FlowEngine.start_flow(
                    db=db,
                    session_id=session_id,
                    client_id=client_id,
                    flow_template=flow_match.flow,
                    language=context_data.get("conversation_language", "en"),
                    trigger_source=flow_match.match_type or "keyword",
                )
                await db.commit()
                return ChatResponse(
                    session_id=session_id,
                    message=flow_response.message,
                    intent=flow_match.flow.flow_name,
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=flow_response.options,
                    is_lead_captured=False,
                    lead_data={},
                )
            # ---------------- INTENT ----------------

            intent_result = await semantic_classify_intent(
                clean_message
            )

            raw_intent = intent_result.intent

            normalized_intent = _normalize_intent(
                raw_intent
            )

            final_intent = _apply_intent_correction(
                normalized_intent,
                clean_message,
            )

            if final_intent != normalized_intent:
                logger.info(
                    "intent_override_applied",
                    extra={
                        "client_id": client_id,
                        "session_id": session_id,
                        "original_intent": normalized_intent,
                        "final_intent": final_intent,
                    },
                )
            lead_keywords = getattr(client, "lead_keywords", None)

            if lead_keywords:
                lead_keywords = [
                    str(k).strip().lower()
                    for k in lead_keywords
                    if str(k).strip()
                ]

                def has_lead_keyword_match() -> bool:
                    for keyword in lead_keywords:
                        pattern = rf"\b{re.escape(keyword)}\b"
                        if re.search(pattern, clean_message_lower):
                            return True
                    return False

                if has_lead_keyword_match():
                    if final_intent not in {"lead_capture", "contact"}:
                        original_intent = final_intent
                        final_intent = "product_inquiry"
                        logger.info(
                            "intent_override_applied",
                            extra={
                                "client_id": client_id,
                                "session_id": session_id,
                                "original_intent": original_intent,
                                "final_intent": "product_inquiry",
                                "reason": "lead_keyword_match",
                            },
                        )
            is_noise_guard = (
                len(clean_message.split()) <= 1
                or clean_message_lower in {"hi", "ok", "yes", "thanks", "thank you"}
            )
            if final_intent in {"product_inquiry", "lead_capture"} and not is_noise_guard:
                # 🔥 FIX: always override with latest meaningful message
                context_data["lead_requirement"] = clean_message

            intent_history = _update_intent_history(context_data, final_intent)

            scoring_message = (
                context_data.get("lead_requirement")
                or clean_message
            )

            lead_score = _compute_lead_score(
                scoring_message,
                final_intent,
                intent_history
            )

            # 🔥 FIX: boost high intent phrases
            high_intent_keywords = {"demo", "price", "cost", "buy", "interested", "call me", "book"}

            if final_intent in {"product_inquiry", "lead_capture"}:
                if any(k in scoring_message.lower() for k in high_intent_keywords):
                    lead_score = max(lead_score, 80)

            # 🔥 FIX
            if is_noise_guard:
                lead_score = 0

            # ✅ UPDATED
            context_data["lead_score"] = lead_score

            if lead_score >= 80:
                context_data["lead_type"] = LeadType.hot
            elif lead_score >= 50:
                context_data["lead_type"] = LeadType.warm
            else:
                context_data["lead_type"] = LeadType.cold

            # 🔥 OPTIONAL (helps analytics later)
            context_data["last_intent"] = final_intent

            threshold = getattr(client, "lead_score_threshold", 70)
            if (
                lead_score >= threshold
                and final_intent not in {"contact", "pricing", "general"}
                and session.lead_fsm_state == LeadFSMState.idle
            ):
                final_intent = "lead_capture"
            elif (
                final_intent != "lead_capture"
                and session.lead_fsm_state == LeadFSMState.idle
                and _should_escalate_to_lead_capture(intent_history, final_intent)
            ):
                final_intent = "lead_capture"
            session.context_data = context_data

            # ---------------- FSM ----------------
            session.lead_fsm_state, context_data = await _handle_lead_fsm(
                db=db,
                session=session,
                message=clean_message,
                intent=final_intent,
                client=client,
                is_low_intent=False,
                skip_llm_trigger=is_noise_guard,
            )

            context_data = dict(context_data or {})
            context_data.setdefault(
                "conversation_language",
                detected_lang,
            )

            context_data.setdefault(
                "script_type",
                "native",
            )
            context_data.setdefault("lead_data", {})
            # 🔥 FIX: prevent noise fallback
            if not context_data.get("lead_requirement"):
                if not is_noise_guard:
                    context_data["lead_requirement"] = clean_message

            session.context_data = context_data
            await db.flush()
            # ---------------- FSM PRIORITY GUARD ----------------
            if session.lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
                logger.info(
                    "FSM_LANGUAGE_DEBUG",
                    extra={
                        "conversation_language": context_data.get("conversation_language"),
                        "user_language": context_data.get("user_language"),
                        "script_type": context_data.get("script_type"),
                        "fsm_state": str(session.lead_fsm_state),
                    },
                )
                assistant_text = _build_fsm_assistant_response(
                    client_name,
                    session.lead_fsm_state,
                    context_data,
                ) or "Please share your name and phone number."
                db.add(
                    ChatMessage(
                        session_id=session_id,
                        role=MessageRole.assistant,
                        content=assistant_text,
                        tokens_used=token_count(assistant_text),
                    )
                )
                await db.commit()
                return ChatResponse(
                    session_id=session_id,
                    message=assistant_text,
                    intent=final_intent,
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                    is_lead_captured=False,
                    lead_data=context_data.get("lead_data", {}),
                )

            # ---------------- RESPONSE INIT ----------------
            assistant_text = ""
            llm_skipped = False
            captured_lead_data = {}

            lead_just_captured = (
                    prev_fsm_state != LeadFSMState.captured
                    and session.lead_fsm_state == LeadFSMState.captured
            )

            retrieval_trace_id: int | None = None

            # ---------------- CAPTURE PREP ----------------
            if (
                session.lead_fsm_state == LeadFSMState.captured
                and lead_just_captured
            ):
                captured_lead_data = context_data.get("lead_data", {}).copy()
                name = captured_lead_data.get("name") or "there"
                language = str(
                    context_data.get(
                        "conversation_language",
                        "en",
                    )
                ).lower()

                assistant_text = _safe_format(
                    _fsm_text(
                        "lead_captured",
                        language,
                    ),
                    name=name,
                    client_name=client_name,
                )
            # ---------------- RETRIEVAL CONTROL ----------------
            # 🔥 FIX: unified skip_retrieval block
            skip_retrieval = (
                    is_noise_guard
                    or final_intent in {"lead_capture"}
                    or session.lead_fsm_state in (
                        LeadFSMState.collecting,
                        LeadFSMState.confirming,
                    )
                    or prev_fsm_state in (
                        LeadFSMState.collecting,
                        LeadFSMState.confirming,
                    )
            )

            # ---------------- RETRIEVAL ----------------

            retrieved_chunks = []
            retrieved_chunk_ids = []

            # Extract requirement context (single source of truth)
            canonical_lead_data = (
                context_data.get("last_captured_lead")
                or captured_lead_data
                or (session.context_data or {}).get("lead_data", {})
            )
            lead_data = dict(canonical_lead_data)
            requirement_context = str(lead_data.get("requirement") or "").strip()

            # Build retrieval query (context-aware)
            if (
                requirement_context
                and requirement_context.lower() not in clean_message_lower
            ):
                retrieval_query = f"{requirement_context} {clean_message}".strip()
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

                    # ✅ FINAL FIX: use retriever output directly (NO double filtering)
                    if retrieval and retrieval.chunks:
                        filtered_chunks = retrieval.chunks

                        for c in filtered_chunks:
                            if getattr(c, "content", None):
                                retrieved_chunks.append({
                                    "text": c.content,
                                    "type": getattr(c, "content_type", None),
                                })

                            if getattr(c, "id", None):
                                retrieved_chunk_ids.append(int(c.id))
                    else:
                        logger.info(
                            "retrieval_empty",
                            extra={
                                "client_id": client_id,
                                "session_id": session_id,
                                "intent": final_intent,
                            },
                        )

                except asyncio.TimeoutError:
                    logger.exception(
                        "retrieval_timeout",
                        extra={
                            "client_id": client_id,
                            "session_id": session_id,
                            "intent": final_intent,
                        },
                    )
                except Exception:
                    logger.exception(
                        "retrieval_failed",
                        extra={
                            "client_id": client_id,
                            "session_id": session_id,
                            "intent": final_intent,
                        },
                    )

            weak_retrieval = _is_weak_retrieval(retrieved_chunks, final_intent)
            logger.warning(
                "RAG_RUNTIME_DEBUG",
                extra={
                    "intent": final_intent,
                    "retrieved_count": len(retrieved_chunks),
                    "weak_retrieval": weak_retrieval,
                    "sample_chunks": [
                        c.get("text", "")[:200]
                        for c in retrieved_chunks[:3]
                    ],
                },
            )

            # 🔥 FETCH LAST MESSAGES FOR CONTEXT (FIX)
            history = (
                await db.execute(
                    select(ChatMessage)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.id.desc())
                    .limit(5)
                )
            ).scalars().all()

            # 🔥 FORMAT HISTORY FOR LLM (FINAL FIX)
            formatted_history = []

            for msg in reversed(history):
                role = getattr(msg.role, "value", "user")
                content = str(getattr(msg, "content", "")).strip()

                if not content or len(content) < 2:
                    continue  # skip noise

                formatted_history.append(f"{role}: {content[:200]}")

            if weak_retrieval:
                logger.info(
                    "weak_retrieval_detected",
                    extra={
                        "client_id": client_id,
                        "session_id": session_id,
                        "intent": final_intent,
                        "chunk_count": len(retrieved_chunks),
                    },
                )

            if final_intent == "contact" and not retrieved_chunks:
                assistant_text = _empty_result_response("contact", client_name)
                llm_skipped = True




            # 🔥 FINAL RESPONSE GUARANTEE (PRODUCTION HYBRID AI + RETRIEVAL)
            if not assistant_text:

                if retrieved_chunks and not weak_retrieval:
                    logger.warning(
                        "RAG_RUNTIME_DEBUG",
                        extra={
                            "intent": final_intent,
                            "retrieved_count": len(retrieved_chunks),
                            "weak_retrieval": weak_retrieval,
                            "sample_chunks": [
                                c.get("text", "")[:200]
                                for c in retrieved_chunks[:3]
                            ],
                        },
                    )

                    fallback_answer = _build_retrieval_first_answer(
                        client_name,
                        retrieved_chunks
                    )

                    prompt = _build_prompt(
                        client,
                        clean_message,
                        history=formatted_history,
                        retrieved_chunks=retrieved_chunks,
                        intent=final_intent,
                        fsm_state=None,
                        requirement_context=requirement_context,
                        context_data=context_data,
                    )

                    try:
                        assistant_text = await llm_router.complete(
                            client=client,
                            prompt=prompt,
                            fallback_message=fallback_answer,
                        )
                    except Exception:
                        logger.exception("llm_rewrite_failed")
                        assistant_text = fallback_answer

                    llm_skipped = False

                # 🔵 Else → full LLM response (AI reasoning + multilingual)
                else:

                    prompt = _build_prompt(
                        client,
                        clean_message,
                        history=formatted_history,  # ✅ important for context awareness
                        retrieved_chunks=retrieved_chunks,
                        intent=final_intent,
                        fsm_state=session.lead_fsm_state.value if session.lead_fsm_state else None,
                        requirement_context=requirement_context,
                        context_data=context_data,
                    )

                    try:
                        assistant_text = await llm_router.complete(
                            client=client,
                            prompt=prompt,
                            fallback_message=_empty_result_response(
                                final_intent,
                                client_name,
                            ),
                        )
                    except Exception:
                        logger.exception("llm_generation_failed")
                        assistant_text = _empty_result_response(final_intent, client_name)

                    llm_skipped = False

                # ---------------- SAFETY (FINAL GUARD) ----------------
                if not assistant_text:
                    assistant_text = _empty_result_response(final_intent, client_name)

            if (
                final_intent == "product_inquiry"
                and session.lead_fsm_state == LeadFSMState.idle
                and context_data.get("lead_score", 0) >= 60
            ):
                assistant_text += "\n\nWould you like our team to contact you with the best options?"

            # ---------------- SAVE ----------------
            db.add(
                ChatMessage(
                    session_id=session_id,
                    role=MessageRole.assistant,
                    content=assistant_text,
                    tokens_used=token_count(assistant_text),
                )
            )

            # ---------------- LEAD EXTRACTION / UPSERT / NOTIFICATION ----------------
            # ✅ UPDATED
            phone = (
                _normalize_phone(captured_lead_data.get("phone") or "")
                or _normalize_phone(context_data.get("last_known_phone") or "")
            )
            name = (captured_lead_data.get("name") or "").strip()
            requirement = (
                (captured_lead_data.get("requirement") or "").strip()
                or context_data.get("lead_requirement")
                or context_data.get("initial_query")
            )

            existing_lead = None

            if (
                    lead_just_captured
                    and captured_lead_data.get("phone")
                    and captured_lead_data.get("name")
                    and phone
            ):

                logger.info(
                    "lead_captured",
                    extra={"phone": phone}
                )

                existing_lead = (
                    await db.execute(
                        select(Lead).where(
                            Lead.client_id == client_id,
                            Lead.phone == phone,
                        )
                    )
                ).scalars().first()

                # ------------------------------------------------
                # UPDATE EXISTING LEAD
                # ------------------------------------------------
                if context_data.get("update_existing_lead"):

                    if existing_lead:

                        existing_lead.name = name

                        if requirement:
                            existing_lead.requirement = requirement

                        existing_lead.last_message = requirement
                        existing_lead.updated_at = func.now()

                        existing_lead.lead_type = context_data.get("lead_type")
                        existing_lead.lead_score = context_data.get("lead_score")
                        existing_lead.business_category = client.business_category
                        existing_lead.intent_type = final_intent
                        existing_lead.preferred_language = context_data.get(
                            "conversation_language"
                        )
                        existing_lead.flow_type = context_data.get("flow_type")
                        existing_lead.qualification_data = context_data.get(
                            "qualification_data",
                            {}
                        )
                        existing_lead.conversation_mode = context_data.get(
                            "conversation_mode",
                            "open"
                        )

                        logger.info(
                            "existing_lead_updated",
                            extra={"phone": phone}
                        )

                # ------------------------------------------------
                # INSERT NEW LEAD
                # ------------------------------------------------
                elif context_data.get("force_new_lead"):

                    new_lead = Lead(
                        client_id=client_id,
                        session_id=session_id,
                        name=name,
                        phone=phone,
                        requirement=requirement,
                        source=channel,
                        is_repeat=True,
                        last_message=requirement,
                        lead_type=context_data.get("lead_type"),
                        lead_score=context_data.get("lead_score"),
                        business_category=client.business_category,
                        intent_type=final_intent,
                        preferred_language=context_data.get(
                            "conversation_language"
                        ),
                        flow_type=context_data.get("flow_type"),
                        qualification_data=context_data.get(
                            "qualification_data",
                            {}
                        ),
                        conversation_mode=context_data.get(
                            "conversation_mode",
                            "open"
                        ),
                    )

                    db.add(new_lead)

                    logger.info(
                        "new_lead_inserted",
                        extra={"phone": phone}
                    )

                # ------------------------------------------------
                # FIRST TIME NORMAL LEAD
                # ------------------------------------------------
                else:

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
                        business_category=client.business_category,
                        intent_type=final_intent,
                        preferred_language=context_data.get(
                            "conversation_language"
                        ),
                        flow_type=context_data.get("flow_type"),
                        qualification_data=context_data.get(
                            "qualification_data",
                            {}
                        ),
                        conversation_mode=context_data.get(
                            "conversation_mode",
                            "open"
                        ),
                    )

                    stmt = stmt.on_conflict_do_update(
                        index_elements=["client_id", "phone"],
                        set_={
                            "name": name,
                            "requirement": requirement if requirement else Lead.requirement,
                            "last_message": requirement,
                            "is_repeat": True,
                            "updated_at": func.now(),

                            "lead_type": context_data.get("lead_type"),
                            "lead_score": context_data.get("lead_score"),

                            "business_category": client.business_category,
                            "intent_type": final_intent,

                            "preferred_language": context_data.get(
                                "conversation_language"
                            ),

                            "flow_type": context_data.get("flow_type"),

                            "qualification_data": context_data.get(
                                "qualification_data",
                                {}
                            ),

                            "conversation_mode": context_data.get(
                                "conversation_mode",
                                "open"
                            ),
                        },
                    )

                    await db.execute(stmt)

                    logger.info(
                        "lead_upsert_done",
                        extra={"phone": phone}
                    )

                # ------------------------------------------------
                # SAVE CONTEXT
                # ------------------------------------------------
                context_data["last_known_phone"] = phone
                context_data["last_known_name"] = name
                context_data["last_captured_lead"] = captured_lead_data

                # 🔥 IMPORTANT
                context_data.pop("force_new_lead", None)
                context_data.pop("update_existing_lead", None)
                context_data.pop("callback_requested", None)
                context_data.pop("reconfirm_existing_lead", None)

                session.context_data = context_data

                session.lead_fsm_state = LeadFSMState.idle

                context_data["lead_data"] = {}

                context_data.pop("next_field", None)
                context_data.pop("validation_error", None)

                session.context_data = context_data

            else:
                session.context_data = context_data

            integration = (
                await db.execute(
                    select(TelegramIntegration).where(
                        TelegramIntegration.client_id == client_id,
                        TelegramIntegration.is_active.is_(True),
                    )
                )
            ).scalars().first()
            await db.commit()

            already_notified = context_data.get("last_notified_phone") == phone

            # 🔥 FIX: ensure notification always triggers after capture
            if (
                    (lead_just_captured or session.lead_fsm_state == LeadFSMState.idle)
                    and phone
                    and name
                    and not already_notified
            ):
                try:
                    from app.services.telegram import get_telegram_service
                    from app.core.encryption import decrypt_token

                    # 🔥 FIX: integration safety handling
                    if not integration:
                        owner_chat_id = None
                        token = None
                    else:
                        owner_chat_id = integration.owner_chat_id
                        encrypted_token = integration.encrypted_bot_token
                        token = decrypt_token(encrypted_token) if encrypted_token else None

                    if owner_chat_id and token:
                        telegram = get_telegram_service(token)

                        lead_type = context_data.get("lead_type")

                        if isinstance(lead_type, LeadType):
                            lead_type_text = lead_type.value.upper()
                        else:
                            lead_type_text = "UNKNOWN"

                        tag = (
                            "♻️ Existing Lead"
                            if existing_lead
                            else "🔥 New Lead"
                        )

                        tag = f"{tag} ({lead_type_text})"

                        # ✅ UPDATED
                        lead_message = (
                            captured_lead_data.get("requirement")
                            or context_data.get("lead_requirement")
                            or context_data.get("initial_query")
                        )
                        intent = context_data.get("last_intent", "unknown")

                        text = (
                            f"{tag}\n\n"
                            f"👤 Name: {name}\n"
                            f"📞 Phone: {phone}\n"
                            f"🎯 Intent: {intent}\n"
                            f"🎯 Requirement: {lead_message}\n"
                            f"📊 Score: {context_data.get('lead_score')}\n"
                        )

                        await telegram.send_text(
                            chat_id=owner_chat_id,
                            text=text,
                        )

                        # ✅ persist notification state
                        context_data["last_notified_phone"] = phone
                        session.context_data = context_data

                        await db.commit()

                        logger.info(
                            "owner_notified",
                            extra={
                                "phone": phone,
                                "lead_type": lead_type,
                                "score": context_data.get("lead_score"),
                            },
                        )

                except Exception:
                    logger.exception("telegram_notification_failed")


            return ChatResponse(
                session_id=session_id,
                message=assistant_text,
                intent=final_intent,
                lead_fsm_state=session.lead_fsm_state,
                retrieved_chunk_ids=retrieved_chunk_ids,
                retrieval_trace_id=retrieval_trace_id,
                suggestions=[],
                is_lead_captured=lead_just_captured,
                lead_data=context_data.get("lead_data", {})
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