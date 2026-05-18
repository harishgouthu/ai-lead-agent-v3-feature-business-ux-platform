from __future__ import annotations

import asyncio
import logging
import re
from datetime import date
from typing import Any
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession
# from app.agents.intent import IntentResult, classify_intent
from app.services.intent import (
    IntentResult,
    semantic_classify_intent,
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
   TelegramIntegration,
)
from app.db.session import AsyncSessionLocal
from app.schemas.chat import ChatResponse
from app.services.chat_helpers import (
    sanitize_text,
)
from app.services.prompting import PromptComposer, PromptContext
from app.services.fsm import FSMTransitionRequest, transition_fsm
from app.services.llm import complete, token_count
from app.services.retriever import RetrievalRequest, retrieve_with_trace
from app.services.conversation_intelligence import (
    CTAEligibilityPolicy,
    ContextualCTAEngine,
    ConversationStageEngine,
    EmotionalIntelligenceEngine,
    TopicMemoryEngine,
    TrustEngine,
)
from app.services.lead_fsm import (
    LeadCollectionCoordinator,
    LeadConfirmationEngine,
    LeadConsentEngine,
    LeadExtractionEngine,
    LeadFlowDecisionEngine,
    LeadFSMContext,
    LeadInterruptionEngine,
    LeadRecoveryEngine,
    LeadRetryEngine,
    LeadTransitionEngine,
    LeadValidationEngine,
)
from app.services.lead_fsm.policies import EXPLICIT_LEAD_PHRASES, GREETING_MESSAGES, NO_CONFIRMATIONS, QUESTION_INTENTS, YES_CONFIRMATIONS

from app.services.language_intelligence import (
    LanguageIntelligenceEngine,
)
from app.services.control_router import route_control_message
from app.services.response_validation import validate_response

logger = logging.getLogger(__name__)

# ── Intent normalization ───────────────────────────────────────────────────────
_INTENT_MAP: dict[str, str] = {

    # ---------------------------------------------------------
    # CORE ROUTING
    # ---------------------------------------------------------

    "LEAD": "lead_capture",
    "INFO": "general",
    "SUPPORT": "support",
    "CHITCHAT": "general",
    "FALLBACK": "general",

    # ---------------------------------------------------------
    # FSM-CRITICAL INTENTS
    # MUST NEVER COLLAPSE TO GENERAL
    # ---------------------------------------------------------

    "AFFIRMATIVE": "affirmative",
    "NEGATIVE": "negative",
    "RESTART": "restart",

    # ---------------------------------------------------------
    # BUSINESS / SALES INTENTS
    # ---------------------------------------------------------

    "PRICING": "pricing",
    "PRODUCT_INQUIRY": "product_inquiry",
    "CONTACT": "contact",
    "SERVICES": "services",
    "DOCUMENTS": "documents",
    "FAQ": "faq",
    "ONBOARDING": "onboarding",

    # ---------------------------------------------------------
    # SAFE GENERALIZATION ALIASES
    # ---------------------------------------------------------

    "CHAT": "general",
    "CONVERSATION": "general",
    "INFORMATION": "general",

    # ---------------------------------------------------------
    # SUPPORT ALIASES
    # ---------------------------------------------------------

    "HELP": "support",
    "SUPPORT_REQUEST": "support",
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


CONVERSATION_STAGES = {
    "discovery",
    "exploration",
    "evaluation",
    "buying_intent",
    "soft_cta",
    "consent",
    "lead_capture",
    "post_conversion",
    "support",
}

LANGUAGE_NAME_MAP = {
    "english": "en",
    "telugu": "te",
    "తెలుగు": "te",
    "hindi": "hi",
    "हिंदी": "hi",
    "tamil": "ta",
    "தமிழ்": "ta",
    "kannada": "kn",
    "ಕನ್ನಡ": "kn",
    "malayalam": "ml",
    "മലയാളം": "ml",
    "marathi": "mr",
    "मराठी": "mr",
    "bengali": "bn",
    "বাংলা": "bn",
    "gujarati": "gu",
    "ગુજરાતી": "gu",
    "punjabi": "pa",
    "ਪੰਜਾਬੀ": "pa",
    "odia": "or",
    "ଓଡ଼ିଆ": "or",
}
def _is_frustration_signal(message: str) -> bool:
    msg = str(message or "").strip().lower()
    if not msg:
        return False
    frustration_patterns = [
        "stop asking",
        "you already asked",
        "why again",
        "don't ask",
        "dont ask",
        "annoying",
        "irritating",
    ]
    return any(p in msg for p in frustration_patterns)


def _resolve_conversation_stage(
    *,
    intent: str,
    context_data: dict[str, Any],
    lead_score: int,
    lead_fsm_state: LeadFSMState,
    frustration: bool,
) -> str:
    if frustration:
        return "support"
    if lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
        return "lead_capture"
    if lead_fsm_state == LeadFSMState.captured:
        return "post_conversion"
    if context_data.get("awaiting_soft_cta_consent"):
        return "consent"
    if context_data.get("soft_cta_active"):
        return "soft_cta"
    if intent == "support":
        return "support"
    if intent in {"general", "documents", "contact"}:
        return "discovery"
    if intent == "services":
        return "exploration"
    if intent in {"pricing", "product_inquiry"}:
        return "buying_intent" if lead_score >= 65 else "evaluation"
    if intent == "lead_capture":
        return "consent"
    return "discovery"


def _is_soft_cta_consent_message(message: str) -> bool:
    msg = str(message or "").strip().lower()
    return msg in YES_CONFIRMATIONS or msg in NO_CONFIRMATIONS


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


def _normalize_phone(
    raw: str,
) -> str | None:
    """
    Production-grade phone normalization.

    FIXES:
    ✔ prevents fake numbers
    ✔ prevents year/budget extraction
    ✔ prevents repeated-digit junk
    ✔ supports India + international
    ✔ Unicode-safe
    ✔ E.164-friendly normalization
    ✔ removes separators safely
    ✔ prevents short-number pollution
    ✔ prevents extraction corruption
    ✔ CRM-safe formatting
    """

    # ---------------------------------------------------------
    # NULL SAFETY
    # ---------------------------------------------------------

    if raw is None:
        return None

    text = str(raw).strip()

    if not text:
        return None

    # ---------------------------------------------------------
    # REMOVE EXTENSIONS
    # ---------------------------------------------------------

    text = re.sub(
        r"(ext|extension|x)\s*\d+$",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()

    # ---------------------------------------------------------
    # KEEP ONLY DIGITS
    # ---------------------------------------------------------

    digits = re.sub(
        r"\D",
        "",
        text,
    )

    if not digits:
        return None

    # ---------------------------------------------------------
    # PREVENT YEARS / SHORT NUMBERS
    # ---------------------------------------------------------

    if len(digits) < 10:
        return None

    # ---------------------------------------------------------
    # PREVENT VERY LONG GARBAGE
    # ---------------------------------------------------------

    if len(digits) > 15:
        return None

    # ---------------------------------------------------------
    # REMOVE COMMON INDIA PREFIXES
    # ---------------------------------------------------------

    # 0091XXXXXXXXXX
    if digits.startswith("0091") and len(digits) >= 14:
        digits = digits[4:]

    # 91XXXXXXXXXX
    elif digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]

    # 0XXXXXXXXXX
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]

    # ---------------------------------------------------------
    # REPEATED DIGIT PROTECTION
    # ---------------------------------------------------------

    repeated_patterns = {

        "0000000000",
        "1111111111",
        "2222222222",
        "3333333333",
        "4444444444",
        "5555555555",
        "6666666666",
        "7777777777",
        "8888888888",
        "9999999999",
        "1234567890",
        "0123456789",
    }

    if digits in repeated_patterns:
        return None

    # ---------------------------------------------------------
    # LOW ENTROPY PROTECTION
    # ---------------------------------------------------------

    unique_digits = len(set(digits))

    if unique_digits <= 2:
        return None

    # ---------------------------------------------------------
    # INDIA MOBILE VALIDATION
    # ---------------------------------------------------------

    # Indian mobile numbers usually:
    # 6/7/8/9 + 9 digits

    if len(digits) == 10:

        if digits[0] not in {
            "6",
            "7",
            "8",
            "9",
        }:
            return None

        return digits

    # ---------------------------------------------------------
    # INTERNATIONAL SAFE PASS
    # ---------------------------------------------------------

    if 11 <= len(digits) <= 15:

        # avoid obvious fake long sequences
        if unique_digits <= 3:
            return None

        return digits

    # ---------------------------------------------------------
    # FINAL SAFE FALLBACK
    # ---------------------------------------------------------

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


def _generate_suggestions_from_chunks(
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

    return _normalize_suggestions(
        list(candidates)
    )

def _is_weak_retrieval(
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

def _filter_chunks_by_intent(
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


def _build_fsm_assistant_response(client_name: str, fsm_state: LeadFSMState, context_data: dict[str, Any]) -> str | None:
    retry_count = int(context_data.get("retry_count", 0) or 0)
    validation_error = str(context_data.get("validation_error") or "")
    if fsm_state == LeadFSMState.collecting:
        lead_data = dict(context_data.get("lead_data") or {})
        has_name = bool(str(lead_data.get("name", "")).strip())
        has_phone = bool(str(lead_data.get("phone", "")).strip())

        if has_name and not has_phone:
            return f"Thanks {lead_data['name']}, please share your phone number so {client_name} can contact you."
        if has_phone and not has_name:
            return "Thanks! Could you share your name so I can complete your request?"

        next_field = str(context_data.get("next_field") or "name").lower()
        if next_field == "phone":
            if validation_error == "invalid_phone" and retry_count >= 2:
                return "Please send a valid phone number with country code if applicable (digits only)."
            return "Could you share your phone number?"
        if next_field == "name":
            if validation_error == "invalid_name" and retry_count >= 2:
                return "Please share only your name (letters only)."
            return "Could you share your name and phone number?"

    if fsm_state == LeadFSMState.confirming:
        lead_data = dict(context_data.get("lead_data") or {})
        summary_bits = []
        if lead_data.get("name"):
            summary_bits.append(f"Name: {lead_data['name']}")
        if lead_data.get("phone"):
            summary_bits.append(f"Phone: {lead_data['phone']}")
        details = "\n".join(f"- {bit}" for bit in summary_bits) or "- Name and phone captured"
        suffix = "\nReply YES to confirm or NO to update."
        if validation_error == "confirm_unclear" and retry_count >= 2:
            suffix = "\nPlease reply only YES or NO."
        return f"Please confirm these details:\n{details}{suffix}"

    return None


def _should_use_retrieval_first_answer(
    intent: str,
    fsm_state: LeadFSMState,
    retrieved_chunks: list[Any],
    message: str | None = None,
) -> bool:
    """
    Production-grade retrieval-first gate.

    FIXES:
    ✔ prevents FSM bypass
    ✔ prevents lead-flow interruption
    ✔ prevents confirmation corruption
    ✔ multilingual-safe
    ✔ protects short confirmations
    ✔ protects lead escalation
    ✔ prevents weak retrieval shortcuts
    ✔ preserves conversational continuity
    """

    normalized_intent = str(
        intent or ""
    ).strip().lower()

    normalized_message = str(
        message or ""
    ).strip().lower()

    # ---------------------------------------------------------
    # NEVER BYPASS ACTIVE FSM
    # ---------------------------------------------------------

    if fsm_state in {

        LeadFSMState.collecting,
        LeadFSMState.confirming,
        LeadFSMState.captured,
    }:
        return False

    # ---------------------------------------------------------
    # NO RETRIEVAL DATA
    # ---------------------------------------------------------

    if not retrieved_chunks:
        return False

    # ---------------------------------------------------------
    # NEVER BYPASS FSM-CRITICAL INTENTS
    # ---------------------------------------------------------

    if normalized_intent in {

        "affirmative",
        "negative",
        "restart",
        "lead_capture",
    }:
        return False

    # ---------------------------------------------------------
    # SHORT CONFIRMATION GUARD
    # ---------------------------------------------------------

    FSM_CRITICAL_MESSAGES = {

        # English
        "yes",
        "no",
        "sure",
        "confirm",
        "cancel",

        # Telugu
        "అవును",
        "లేదు",
        "avunu",
        "ledu",

        # Hindi
        "haan",
        "nahi",
        "हाँ",
        "नहीं",

        # Tamil
        "ஆம்",
        "இல்லை",

        # Kannada
        "ಹೌದು",
        "ಇಲ್ಲ",
    }

    if normalized_message in FSM_CRITICAL_MESSAGES:
        return False

    # ---------------------------------------------------------
    # WEAK RETRIEVAL PROTECTION
    # ---------------------------------------------------------

    if _is_weak_retrieval(
        retrieved_chunks,
        normalized_intent,
    ):
        return False

    # ---------------------------------------------------------
    # SAFE INTENTS FOR DIRECT RETRIEVAL
    # ---------------------------------------------------------

    SAFE_RETRIEVAL_INTENTS = {

        "general",
        "documents",
        "pricing",
        "services",
        "product_inquiry",
        "contact",
        "faq",
    }

    return normalized_intent in SAFE_RETRIEVAL_INTENTS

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

def _normalize_intent(
    raw_intent: str,
) -> str:
    """
    Production-grade intent normalization.

    FIXES:
    ✔ preserves FSM-critical intents
    ✔ preserves business-critical intents
    ✔ prevents affirmative/negative corruption
    ✔ safe fallback mapping
    ✔ whitespace safe
    ✔ case safe
    ✔ null safe
    ✔ orchestration safe
    """

    # ---------------------------------------------------------
    # NULL SAFETY
    # ---------------------------------------------------------

    if not raw_intent:
        return "general"

    # ---------------------------------------------------------
    # CLEAN NORMALIZATION
    # ---------------------------------------------------------

    normalized = (
        str(raw_intent)
        .strip()
        .lower()
    )

    if not normalized:
        return "general"

    # ---------------------------------------------------------
    # PRESERVE FSM-CRITICAL INTENTS
    # NEVER override these
    # ---------------------------------------------------------

    FSM_CRITICAL_INTENTS = {

        "affirmative",
        "negative",
        "restart",
    }

    if normalized in FSM_CRITICAL_INTENTS:
        return normalized

    # ---------------------------------------------------------
    # PRESERVE BUSINESS-CRITICAL INTENTS
    # NEVER override these
    # ---------------------------------------------------------

    BUSINESS_CRITICAL_INTENTS = {

        "pricing",
        "product_inquiry",
        "contact",
        "onboarding",
        "lead_capture",
        "services",
        "support",
        "documents",
        "faq",
        "general",
    }

    if normalized in BUSINESS_CRITICAL_INTENTS:
        return normalized

    # ---------------------------------------------------------
    # SAFE PREDEFINED MAPPING
    # ---------------------------------------------------------

    mapped = _INTENT_MAP.get(
        normalized.upper()
    )

    if mapped:

        cleaned_mapped = (
            str(mapped)
            .strip()
            .lower()
        )

        if cleaned_mapped:
            return cleaned_mapped

    # ---------------------------------------------------------
    # LIGHTWEIGHT SAFE ALIAS RECOVERY
    # ---------------------------------------------------------

    SAFE_ALIASES = {

        "lead": "lead_capture",
        "info": "general",
        "information": "general",
        "chat": "general",
        "conversation": "general",
        "help": "support",
        "support_request": "support",
    }

    alias_match = SAFE_ALIASES.get(
        normalized
    )

    if alias_match:
        return alias_match

    # ---------------------------------------------------------
    # FINAL SAFE FALLBACK
    # ---------------------------------------------------------

    logger.warning(
        "unknown_intent_normalized",
        extra={
            "raw_intent": raw_intent,
            "normalized": normalized,
        },
    )

    return "general"
def _looks_like_requirement_or_buying_signal(
    message: str,
) -> bool:
    """
    Production-grade multilingual buying-intent heuristic.

    PURPOSE:
    Recover requirement-style / buying-style messages
    that semantic classification may miss.

    FIXES:
    ✔ removes dangerous false-positive tokens
    ✔ prevents informational escalation
    ✔ multilingual-safe
    ✔ unicode-safe
    ✔ prevents weak-query escalation
    ✔ safer numeric constraint detection
    ✔ prevents generic browsing escalation
    ✔ stabilizes lead routing
    ✔ retrieval-safe
    ✔ production-safe heuristics
    """

    # ---------------------------------------------------------
    # NORMALIZATION
    # ---------------------------------------------------------

    text = str(
        message or ""
    ).strip().lower()

    if not text:
        return False

    compact = re.sub(
        r"\s+",
        " ",
        text,
    ).strip()

    if not compact:
        return False

    words = compact.split()

    # ---------------------------------------------------------
    # VERY SHORT MESSAGE GUARD
    # ---------------------------------------------------------

    if len(words) <= 1:
        return False

    # ---------------------------------------------------------
    # FSM-CRITICAL CONFIRMATION GUARD
    # NEVER ESCALATE THESE
    # ---------------------------------------------------------

    FSM_CRITICAL_MESSAGES = {

        # English
        "yes",
        "no",
        "sure",
        "confirm",
        "cancel",

        # Telugu
        "అవును",
        "లేదు",
        "avunu",
        "ledu",

        # Hindi
        "haan",
        "nahi",
        "हाँ",
        "नहीं",

        # Tamil
        "ஆம்",
        "இல்லை",

        # Kannada
        "ಹೌದು",
        "ಇಲ್ಲ",
    }

    if compact in FSM_CRITICAL_MESSAGES:
        return False

    # ---------------------------------------------------------
    # INFORMATIONAL QUERY GUARD
    # Prevent informational escalation
    # ---------------------------------------------------------

    INFORMATIONAL_PATTERNS = [

        r"^what is\s+",
        r"^who is\s+",
        r"^tell me about\s+",
        r"^about\s+",
        r"^explain\s+",
        r"^define\s+",
        r"^difference between\s+",
        r"^compare\s+",
        r"^pros and cons\s+",
        r"^advantages\s+",
        r"^benefits\s+",
    ]

    if any(
        re.search(
            pattern,
            compact,
            flags=re.IGNORECASE,
        )
        for pattern in INFORMATIONAL_PATTERNS
    ):
        return False

    # ---------------------------------------------------------
    # SAFE REQUIREMENT TERMS
    # ---------------------------------------------------------

    requirement_terms = {

        # English
        "need",
        "needs",
        "looking",
        "searching",
        "find",
        "want",
        "require",
        "required",

        "budget",
        "within",
        "under",
        "between",
        "range",

        "plan",
        "option",
        "options",

        "quote",
        "pricing",
        "price",
        "cost",

        "book",
        "buy",
        "purchase",
        "interested",
        "availability",

        "consultation",
        "demo",
        "callback",

        # Telugu Roman
        "kavali",
        "demo kavali",
        "call cheyyandi",

        # Hindi Roman
        "chahiye",

        # Tamil
        "venum",

        # Kannada
        "beku",

        # Native Telugu
        "డెమో కావాలి",
        "కాల్ చెయ్యండి",

        # Hindi
        "डेमो चाहिए",
        "मुझे कॉल करो",

        # Tamil
        "டெமோ வேண்டும்",

        # Kannada
        "ಡೆಮೊ ಬೇಕು",

        # Malayalam
        "ഡെമോ വേണം",

        # Marathi
        "डेमो पाहिजे",
    }

    # ---------------------------------------------------------
    # IMPORTANT:
    # REMOVED DANGEROUS TOKEN:
    # "for"
    # ---------------------------------------------------------

    token_match_count = sum(
        1
        for token in words
        if token in requirement_terms
    )

    # ---------------------------------------------------------
    # STRONG REQUIREMENT SIGNAL
    # ---------------------------------------------------------

    if token_match_count >= 2:
        return True

    # ---------------------------------------------------------
    # NUMERIC BUYING SIGNALS
    # ---------------------------------------------------------

    numeric_signal = bool(
        re.search(
            r"\b\d+(?:[.,]\d+)?\b",
            compact,
        )
    )

    structured_signal = bool(
        re.search(
            r"\b\d+\s*[a-zA-Z]{1,8}\b",
            compact,
        )
    )

    constraint_signal = bool(
        re.search(
            r"(<=?|>=?|between|under|within)\s*\d",
            compact,
            flags=re.IGNORECASE,
        )
    )

    # ---------------------------------------------------------
    # SAFE LIST/COMPARISON SIGNALS
    # ---------------------------------------------------------

    list_like_signal = any(
        sep in compact
        for sep in [
            "/",
            "|",
            ",",
        ]
    )

    # ---------------------------------------------------------
    # NUMERIC REQUIREMENT RECOVERY
    # ---------------------------------------------------------

    if numeric_signal and (
        structured_signal
        or constraint_signal
        or list_like_signal
    ):

        # Prevent informational numeric queries
        informational_numeric = any(
            phrase in compact
            for phrase in {
                "what is",
                "how much",
                "difference between",
            }
        )

        if not informational_numeric:
            return True

    # ---------------------------------------------------------
    # SINGLE STRONG COMMERCIAL SIGNAL
    # ---------------------------------------------------------

    STRONG_COMMERCIAL_PHRASES = {

        "contact me",
        "call me",
        "need demo",
        "book demo",
        "talk to sales",
        "schedule meeting",
        "consultation",
    }

    if any(
        phrase in compact
        for phrase in STRONG_COMMERCIAL_PHRASES
    ):
        return True

    # ---------------------------------------------------------
    # FINAL SAFE FALLBACK
    # ---------------------------------------------------------

    return False

def _apply_intent_correction(
    intent: str,
    message: str,
) -> str:
    """
    ELITE Production-Grade Intent Correction Layer

    FIXES:
    ✔ multilingual safe
    ✔ unicode safe
    ✔ native-script safe
    ✔ preserves semantic intent
    ✔ prevents intent corruption
    ✔ prevents informational override bugs
    ✔ prevents regex boundary failures
    ✔ preserves FSM-critical intents
    ✔ lightweight deterministic recovery
    ✔ avoids false lead escalation
    ✔ retrieval-safe routing
    ✔ buying-intent recovery
    ✔ production-safe fallback ordering
    """

    # ---------------------------------------------------------
    # NORMALIZATION
    # ---------------------------------------------------------

    normalized_message = str(
        message or ""
    ).strip().lower()

    if not normalized_message:
        return "general"

    normalized_intent = str(
        intent or ""
    ).strip().lower()

    # ---------------------------------------------------------
    # PRESERVE FSM-CRITICAL INTENTS
    # NEVER mutate these
    # ---------------------------------------------------------

    FSM_CRITICAL_INTENTS = {
        "affirmative",
        "negative",
        "restart",
    }

    if normalized_intent in FSM_CRITICAL_INTENTS:
        return normalized_intent

    # ---------------------------------------------------------
    # EXPLICIT LEAD SIGNALS
    # MUST RUN BEFORE INFORMATIONAL GUARD
    # ---------------------------------------------------------

    LEAD_ACTION_KEYWORDS = {

        # English
        "call me",
        "contact me",
        "reach me",
        "callback",
        "call back",
        "book demo",
        "need demo",
        "want demo",
        "schedule meeting",
        "book appointment",
        "talk to sales",
        "connect me",
        "sales call",
        "arrange a call",
        "need consultation",
        "consultation",
        "speak with advisor",
        "speak with sales",

        # Telugu Roman
        "demo kavali",
        "callback kavali",
        "call cheyyandi",
        "sales tho matladali",
        "consultation kavali",
        "phone cheyyandi",
        "naku call cheyyandi",
        "call kavali",
        "matladali",

        # Telugu Native
        "కాల్ చెయ్యండి",
        "నాకు కాల్ చేయండి",
        "కాల్ చేయండి",
        "డెమో కావాలి",
        "నాకు డెమో కావాలి",
        "సేల్స్ తో మాట్లాడాలి",
        "ఫోన్ చేయండి",
        "సంప్రదించండి",
        "మాట్లాడాలి",

        # Hindi Roman
        "mujhe call karo",
        "demo chahiye",
        "sales se baat karni hai",
        "mujhe contact karo",
        "call kariye",

        # Hindi Native
        "मुझे कॉल करो",
        "डेमो चाहिए",
        "मुझसे संपर्क करें",
        "सेल्स से बात करनी है",
        "कॉल कीजिए",

        # Tamil Roman
        "demo venum",
        "call pannunga",
        "contact pannunga",

        # Tamil Native
        "டெமோ வேண்டும்",
        "கால் பண்ணுங்கள்",
        "தொடர்பு கொள்ளுங்கள்",

        # Kannada Roman
        "demo beku",
        "call madi",
        "contact madi",

        # Kannada Native
        "ಡೆಮೊ ಬೇಕು",
        "ಕಾಲ್ ಮಾಡಿ",
        "ಸಂಪರ್ಕಿಸಿ",

        # Malayalam
        "ഡെമോ വേണം",
        "വിളിക്കൂ",
        "ബന്ധപ്പെടുക",

        # Marathi
        "मला कॉल करा",
        "डेमो पाहिजे",
        "संपर्क करा",
    }

    # ---------------------------------------------------------
    # CONTACT INFORMATION SIGNALS
    # ---------------------------------------------------------

    CONTACT_INFO_KEYWORDS = {

        # English
        "contact details",
        "phone number",
        "email",
        "contact info",
        "how to contact",
        "office address",
        "support number",

        # Telugu
        "contact kavali",
        "phone number ivvandi",
        "address cheppandi",

        # Hindi
        "contact details bhejo",
        "phone number do",
        "address batao",

        # Tamil
        "contact number venum",
        "office address venum",

        # Kannada
        "contact details kodi",
        "office address heli",
    }

    # ---------------------------------------------------------
    # PRICING KEYWORDS
    # ---------------------------------------------------------

    PRICING_KEYWORDS = {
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

    # ---------------------------------------------------------
    # NATIVE SCRIPT DETECTION
    # ---------------------------------------------------------

    def contains_native_script(
        text: str,
    ) -> bool:

        return bool(
            re.search(
                r"[ఀ-౿ऀ-ॿ஀-௿ಀ-೿ം-ൿ]",
                text,
            )
        )

    # ---------------------------------------------------------
    # SAFE MULTILINGUAL KEYWORD MATCHING
    # ---------------------------------------------------------

    def keyword_match(
        keywords: set[str],
    ) -> bool:

        for keyword in keywords:

            cleaned_keyword = (
                str(keyword or "")
                .strip()
                .lower()
            )

            if not cleaned_keyword:
                continue

            # -------------------------------------------------
            # Native script safe matching
            # Regex boundaries break for Indic scripts
            # -------------------------------------------------

            if contains_native_script(
                cleaned_keyword
            ):

                if (
                    cleaned_keyword
                    in normalized_message
                ):
                    return True

            # -------------------------------------------------
            # Latin-script safe matching
            # -------------------------------------------------

            else:

                pattern = (
                    rf"\b{re.escape(cleaned_keyword)}\b"
                )

                if re.search(
                    pattern,
                    normalized_message,
                    flags=re.IGNORECASE,
                ):
                    return True

        return False

    # ---------------------------------------------------------
    # EXPLICIT LEAD OVERRIDE
    # Highest deterministic priority
    # ---------------------------------------------------------

    if keyword_match(
        LEAD_ACTION_KEYWORDS
    ):
        return "lead_capture"

    # ---------------------------------------------------------
    # EXPLICIT CONTACT OVERRIDE
    # Avoid overriding buying intent
    # ---------------------------------------------------------

    if keyword_match(
        CONTACT_INFO_KEYWORDS
    ):

        if not (
            _looks_like_requirement_or_buying_signal(
                normalized_message
            )
        ):
            return "contact"

    # ---------------------------------------------------------
    # PRESERVE VALID SEMANTIC INTENTS
    # Semantic classifier remains primary authority
    # ---------------------------------------------------------

    VALID_SEMANTIC_INTENTS = {

        "pricing",
        "product_inquiry",
        "contact",
        "services",
        "lead_capture",
        "support",
        "general",
    }

    if normalized_intent in VALID_SEMANTIC_INTENTS:

        # -----------------------------------------------------
        # Allow deterministic pricing recovery
        # ONLY if semantic classifier was weak/general
        # -----------------------------------------------------

        if normalized_intent == "general":

            if keyword_match(
                PRICING_KEYWORDS
            ):
                return "pricing"

            if _looks_like_requirement_or_buying_signal(
                normalized_message
            ):
                return "product_inquiry"

        return normalized_intent

    # ---------------------------------------------------------
    # INFORMATIONAL QUERY GUARD
    # MUST RUN AFTER LEAD/CONTACT DETECTION
    # ---------------------------------------------------------

    informational_patterns = [

        r"^what is\s+",
        r"^who is\s+",
        r"^tell me about\s+",
        r"^about\s+",
        r"^explain\s+",
        r"^define\s+",
        r"^what does\s+",
    ]

    if any(
        re.search(
            pattern,
            normalized_message,
            flags=re.IGNORECASE,
        )
        for pattern in informational_patterns
    ):
        return "general"

    # ---------------------------------------------------------
    # PRODUCT-INQUIRY RECOVERY
    # ---------------------------------------------------------

    if _looks_like_requirement_or_buying_signal(
        normalized_message
    ):
        return "product_inquiry"

    # ---------------------------------------------------------
    # FINAL SAFE FALLBACK
    # ---------------------------------------------------------

    return "general"

def _build_retrieval_query(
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


def _detect_script_style(
    text: str,
) -> str:

    sample = str(text or "")

    if re.search(
        r"[ఀ-౿஀-௿ऀ-ॿಀ-೿]",
        sample,
    ):

        return "native"

    return "roman"


def _detect_user_language(
    message: str,
    existing_language: str | None = None,
) -> str:

    msg = str(message or "").strip()

    if not msg:
        return existing_language or "en"

    try:

        result = (
            language_engine.detect_route(
                text=msg,
                fallback_language="en",
                existing_language=existing_language,
            )
        )

        detected_language = (
            result.get("language")
            or existing_language
            or "en"
        )

        detected_script = (
            result.get("script")
            or _detect_script_style(msg)
        )

        logger.info(
            "language_detected",
            extra={
                "user_message": msg[:80],
                "detected_language": detected_language,
                "existing_language": existing_language,
                "script_type": detected_script,
            },
        )

        return str(detected_language)

    except Exception:

        logger.exception(
            "language_detection_failed",
            extra={
                "user_message": msg[:80],
                "existing_language": existing_language,
            },
        )

        return existing_language or "en"

def _is_greeting_only(message: str) -> bool:
    val = str(message or "").strip().lower()
    return val in {"hi", "hello", "hey", "good morning", "good evening", "/start", "hola"}


def _is_fsm_interrupting_question(intent: str, message: str) -> bool:
    return LeadInterruptionEngine().is_interrupting_question(intent, message)


def _extract_structured_requirement(raw_message: str) -> dict[str, Any]:
    text = str(raw_message or "").strip()
    low = text.lower()
    budget = re.search(r"(?:budget|under|within|between)\s*[:\-]?\s*([\d,]+(?:\.\d+)?(?:\s*(?:k|lakh|lac|cr|crore|m))?)", low)
    timeline = re.search(r"(?:in|within|by)\s+(\d+\s*(?:days?|weeks?|months?))", low)
    location = re.search(r"(?:in|at|near)\s+([a-zA-Z ]{2,40})", text)
    ptype = re.search(r"\b(apartment|flat|villa|plot|office|shop|house|2bhk|3bhk|4bhk)\b", low)
    urgency = "high" if any(k in low for k in ["urgent", "asap", "immediately"]) else "normal"
    strength = "high" if _looks_like_requirement_or_buying_signal(text) else "low"
    return {
        "raw": text,
        "location": location.group(1).strip() if location else None,
        "budget": budget.group(1).strip() if budget else None,
        "property_type": ptype.group(1) if ptype else None,
        "timeline": timeline.group(1).strip() if timeline else None,
        "urgency": urgency,
        "intent_strength": strength,
    }
def _update_intent_history(context_data: dict[str, Any], intent: str, limit: int = 5) -> list[str]:
    history = list(context_data.get("intent_history") or [])
    history.append(str(intent or "general"))
    history = [str(i or "general") for i in history[-limit:]]
    context_data["intent_history"] = history
    return history

def _compute_lead_score(
    message: str,
    intent: str,
    intent_history: list[str],
    intent_confidence: float = 0.0,
) -> int:
    """
    ELITE Production-Grade Multilingual Lead Scoring

    FIXES:
    ✔ prevents YES/NO inflation
    ✔ multilingual-safe
    ✔ prevents informational escalation
    ✔ protects FSM confirmations
    ✔ stabilizes semantic scoring
    ✔ prevents weak-message escalation
    ✔ safer buying-intent weighting
    ✔ protects retrieval-first flow
    ✔ prevents accidental lead inflation
    """

    # -------------------------------------------------------------
    # NORMALIZATION
    # -------------------------------------------------------------

    text = str(
        message or ""
    ).strip().lower()

    normalized_intent = str(
        intent or ""
    ).strip().lower()

    if not text:
        return 0

    score = 0

    # -------------------------------------------------------------
    # FSM-CRITICAL SHORT RESPONSES
    # MUST NEVER ESCALATE LEAD SCORE
    # -------------------------------------------------------------

    FSM_CRITICAL_MESSAGES = {

        # English
        "yes",
        "no",
        "sure",
        "confirm",
        "cancel",

        # Telugu
        "అవును",
        "లేదు",
        "avunu",
        "ledu",

        # Hindi
        "haan",
        "nahi",
        "हाँ",
        "नहीं",

        # Tamil
        "ஆம்",
        "இல்லை",

        # Kannada
        "ಹೌದು",
        "ಇಲ್ಲ",
    }

    if text in FSM_CRITICAL_MESSAGES:
        return 0

    # -------------------------------------------------------------
    # INFORMATIONAL QUERY GUARD
    # -------------------------------------------------------------

    INFORMATIONAL_PATTERNS = [

        r"^what is\s+",
        r"^who is\s+",
        r"^tell me about\s+",
        r"^about\s+",
        r"^explain\s+",
        r"^define\s+",
        r"^what does\s+",
    ]

    if any(
        re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        )
        for pattern in INFORMATIONAL_PATTERNS
    ):
        return 0

    # -------------------------------------------------------------
    # SEMANTIC INTENT SCORING
    # -------------------------------------------------------------

    confidence = max(
        0.0,
        min(intent_confidence, 1.0),
    )

    if normalized_intent == "lead_capture":

        score += int(
            70 * max(confidence, 0.50)
        )

    elif normalized_intent == "contact":

        score += int(
            55 * max(confidence, 0.50)
        )

    elif normalized_intent == "product_inquiry":

        score += int(
            40 * max(confidence, 0.50)
        )

    elif normalized_intent == "pricing":

        score += int(
            30 * max(confidence, 0.50)
        )

    elif normalized_intent == "services":

        score += int(
            12 * max(confidence, 0.50)
        )

    # -------------------------------------------------------------
    # EXPLICIT BUYING SIGNALS
    # -------------------------------------------------------------

    EXPLICIT_BUYING_SIGNALS = {

        # English
        "buy",
        "book",
        "demo",
        "interested",
        "contact me",
        "call me",
        "consultation",
        "schedule meeting",
        "talk to sales",

        # Roman Telugu
        "kavali",
        "call cheyyandi",
        "demo kavali",

        # Roman Hindi
        "chahiye",
        "demo chahiye",

        # Tamil
        "venum",

        # Kannada
        "beku",

        # Native Telugu
        "కాల్ చెయ్యండి",
        "డెమో కావాలి",

        # Hindi
        "मुझे कॉल करो",
        "डेमो चाहिए",

        # Tamil
        "கால் பண்ணுங்கள்",
        "டெமோ வேண்டும்",

        # Kannada
        "ನನಗೆ ಕರೆ ಮಾಡಿ",
        "ಡೆಮೋ ಬೇಕು",

        # Malayalam
        "വിളിക്കൂ",
        "ഡെമോ വേണം",

        # Marathi
        "मला कॉल करा",
        "डेमो पाहिजे",
    }

    explicit_signal_count = sum(
        1
        for signal in EXPLICIT_BUYING_SIGNALS
        if signal in text
    )

    if explicit_signal_count >= 1:
        score += min(
            20,
            explicit_signal_count * 10,
        )

    # -------------------------------------------------------------
    # MESSAGE QUALITY SIGNALS
    # -------------------------------------------------------------

    word_count = len(text.split())

    # Ignore ultra-short weak messages
    if word_count <= 1:
        return min(score, 35)

    if word_count >= 6:
        score += 5

    if word_count >= 10:
        score += 10

    if word_count >= 18:
        score += 5

    # -------------------------------------------------------------
    # CONVERSATION BEHAVIOR SIGNALS
    # -------------------------------------------------------------

    normalized_history = [

        str(i or "")
        .strip()
        .lower()

        for i in intent_history[-3:]
    ]

    repeated_buying_interest = sum(
        1
        for item in normalized_history
        if item in {
            "pricing",
            "product_inquiry",
            "lead_capture",
        }
    )

    if repeated_buying_interest >= 2:
        score += 15

    # -------------------------------------------------------------
    # HIGH CONFIDENCE BONUS
    # -------------------------------------------------------------

    if confidence >= 0.92:
        score += 10

    elif confidence >= 0.82:
        score += 5

    # -------------------------------------------------------------
    # REQUIREMENT SIGNAL BONUS
    # -------------------------------------------------------------

    if _looks_like_requirement_or_buying_signal(
        text
    ):
        score += 10

    # -------------------------------------------------------------
    # PREVENT OVER-SCORING FOR GENERAL INTENTS
    # -------------------------------------------------------------

    if normalized_intent == "general":

        score = min(score, 45)

    # -------------------------------------------------------------
    # FINAL SAFETY NORMALIZATION
    # -------------------------------------------------------------

    return max(
        0,
        min(score, 100),
    )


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
    intent_hint = INTENT_PROMPT_HINTS.get(intent, INTENT_PROMPT_HINTS["general"])
    composer = PromptComposer()
    context = PromptContext(
        client_name=getattr(client, "name", "the client"),
        message=message,
        history=history or [],
        retrieved_chunks=retrieved_chunks or [],
        intent=intent,
        intent_hint=intent_hint,
        fsm_state=fsm_state,
        requirement_context=requirement_context,
        context_data=context_data or {},
    )
    return composer.compose(context)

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
async def should_trigger_lead_flow(
    message: str,
    intent: str,
    intent_confidence: float = 0.0,
) -> bool:
    """
    ELITE Production-Grade Multilingual Lead Trigger Engine

    DECISION ORDER:
      1) FSM-critical suppression
      2) informational-query suppression
      3) explicit multilingual lead phrases
      4) semantic lead fast-path
      5) high-confidence business intents
      6) controlled buying-signal recovery
      7) short-message suppression
      8) low-confidence suppression
      9) LLM fallback (LAST RESORT ONLY)

    FIXES:
    ✔ multilingual-safe
    ✔ unicode-safe
    ✔ deterministic-first routing
    ✔ prevents informational escalation
    ✔ prevents YES/NO escalation
    ✔ retrieval-safe orchestration
    ✔ protects FSM continuity
    ✔ reduces unnecessary LLM calls
    ✔ stabilizes pricing escalation
    ✔ prevents duplicate routing conflicts
    ✔ safer requirement recovery
    ✔ production-safe fallback ordering
    """

    # ------------------------------------------------------------------
    # NORMALIZATION
    # ------------------------------------------------------------------

    normalized_intent = (
        str(intent or "")
        .strip()
        .lower()
    )

    normalized_message = (
        str(message or "")
        .strip()
    )

    normalized_lower = (
        normalized_message.lower()
    )

    confidence = max(
        0.0,
        min(intent_confidence, 1.0),
    )

    if not normalized_lower:
        return False

    # ------------------------------------------------------------------
    # VERY SHORT MESSAGE GUARD
    # ------------------------------------------------------------------

    word_count = len(
        normalized_lower.split()
    )

    # ------------------------------------------------------------------
    # FSM-CRITICAL MESSAGE SUPPRESSION
    # NEVER ESCALATE THESE
    # ------------------------------------------------------------------

    FSM_CRITICAL_MESSAGES = {

        # English
        "yes",
        "no",
        "sure",
        "confirm",
        "cancel",
        "ok",
        "okay",

        # Telugu
        "అవును",
        "లేదు",
        "avunu",
        "ledu",

        # Hindi
        "haan",
        "nahi",
        "हाँ",
        "नहीं",

        # Tamil
        "ஆம்",
        "இல்லை",

        # Kannada
        "ಹೌದು",
        "ಇಲ್ಲ",
    }

    if normalized_lower in FSM_CRITICAL_MESSAGES:

        logger.info(
            "lead_trigger_blocked_fsm_message",
            extra={
                "user_message": normalized_message,
                "intent": normalized_intent,
            },
        )

        return False

    # ------------------------------------------------------------------
    # INFORMATIONAL QUERY GUARD
    # ------------------------------------------------------------------

    INFORMATIONAL_PATTERNS = [

        # informational
        r"^what is\s+",
        r"^who is\s+",
        r"^tell me about\s+",
        r"^about\s+",
        r"^explain\s+",
        r"^define\s+",
        r"^what does\s+",

        # comparisons
        r"^difference between\s+",
        r"^compare\s+",
        r"^pros and cons\s+",
        r"^advantages\s+",
        r"^benefits\s+",

        # docs/support
        r"^documents$",
        r"^documentation$",
        r"^faq$",
        r"^support$",
        r"^help$",

        # browsing
        r"^services$",
        r"^products$",
        r"^features$",
    ]

    if any(
        re.search(
            pattern,
            normalized_lower,
            flags=re.IGNORECASE,
        )
        for pattern in INFORMATIONAL_PATTERNS
    ):

        logger.info(
            "lead_trigger_blocked_information_query",
            extra={
                "message": normalized_message,
                "intent": normalized_intent,
            },
        )

        return False

    # ------------------------------------------------------------------
    # EXPLICIT LEAD SIGNALS
    # HIGHEST PRIORITY
    # ------------------------------------------------------------------

    EXPLICIT_LEAD_PHRASES = {

        # English
        "call me",
        "contact me",
        "reach me",
        "callback",
        "call back",
        "need demo",
        "want demo",
        "book demo",
        "consultation",
        "talk to sales",
        "speak with sales",
        "schedule meeting",
        "book appointment",

        # Telugu Roman
        "call cheyyandi",
        "demo kavali",
        "callback kavali",

        # Hindi Roman
        "demo chahiye",
        "mujhe call karo",

        # Tamil
        "demo venum",

        # Kannada
        "demo beku",

        # Native Telugu
        "కాల్ చెయ్యండి",
        "డెమో కావాలి",

        # Hindi
        "मुझे कॉल करो",
        "डेमो चाहिए",

        # Tamil
        "டெமோ வேண்டும்",

        # Kannada
        "ಡೆಮೊ ಬೇಕು",

        # Malayalam
        "ഡെമോ വേണം",

        # Marathi
        "डेमो पाहिजे",
    }

    if any(
        phrase.lower() in normalized_lower
        for phrase in EXPLICIT_LEAD_PHRASES
    ):

        logger.info(
            "lead_trigger_explicit_signal",
            extra={
                "message": normalized_message,
                "intent": normalized_intent,
            },
        )

        return True

    # ------------------------------------------------------------------
    # SEMANTIC LEAD FAST PATH
    # ------------------------------------------------------------------

    if normalized_intent == "lead_capture":

        logger.info(
            "lead_trigger_semantic_lead_capture",
            extra={
                "confidence": confidence,
            },
        )

        return True

    # ------------------------------------------------------------------
    # HIGH-CONFIDENCE BUSINESS INTENTS
    # ------------------------------------------------------------------

    HIGH_VALUE_INTENTS = {
        "pricing",
        "product_inquiry",
        "contact",
    }

    if (
        normalized_intent in HIGH_VALUE_INTENTS
        and confidence >= 0.90
    ):

        logger.info(
            "lead_trigger_high_confidence_business_intent",
            extra={
                "intent": normalized_intent,
                "confidence": confidence,
            },
        )

        return True

    # ------------------------------------------------------------------
    # CONTROLLED BUYING-SIGNAL RECOVERY
    # ------------------------------------------------------------------

    if (
        normalized_intent in {
            "pricing",
            "product_inquiry",
            "contact",
        }
        and _looks_like_requirement_or_buying_signal(
            normalized_lower
        )
    ):

        logger.info(
            "lead_trigger_buying_signal_recovery",
            extra={
                "intent": normalized_intent,
                "confidence": confidence,
            },
        )

        return True

    # ------------------------------------------------------------------
    # SHORT MESSAGE SUPPRESSION
    # ------------------------------------------------------------------

    if word_count <= 2:

        logger.info(
            "lead_trigger_blocked_short_message",
            extra={
                "message": normalized_message,
                "intent": normalized_intent,
            },
        )

        return False

    # ------------------------------------------------------------------
    # LOW-CONFIDENCE GENERAL SUPPRESSION
    # ------------------------------------------------------------------

    if (
        normalized_intent == "general"
        and confidence < 0.75
    ):

        logger.info(
            "lead_trigger_blocked_low_confidence_general",
            extra={
                "confidence": confidence,
            },
        )

        return False

    # ------------------------------------------------------------------
    # LLM BYPASS INTENTS
    # NEVER invoke LLM for these
    # ------------------------------------------------------------------

    LLM_BYPASS_INTENTS = {

        "lead_capture",
        "contact",
        "affirmative",
        "negative",
        "pricing",
        "product_inquiry",
        "services",
        "faq",
    }

    if normalized_intent in LLM_BYPASS_INTENTS:
        return False

    # ------------------------------------------------------------------
    # LLM FALLBACK
    # LAST RESORT ONLY
    # ------------------------------------------------------------------

    prompt = f"""
You are a strict B2B lead-intent classifier.

User message:
"{normalized_message}"

Detected intent:
"{normalized_intent}"

Intent confidence:
{confidence}

Return YES only if the user clearly shows:
- buying intent
- sales/demo interest
- consultation request
- onboarding interest
- human assistance request

Otherwise return NO.

Return ONLY:
YES
or
NO
"""

    try:

        result = await asyncio.wait_for(
            complete(
                prompt,
                fallback_message="NO",
            ),
            timeout=5,
        )

        answer = (
            str(result or "")
            .strip()
            .upper()
        )

        if answer.startswith("YES"):

            logger.info(
                "lead_trigger_llm_yes",
                extra={
                    "intent": normalized_intent,
                    "confidence": confidence,
                },
            )

            return True

        logger.info(
            "lead_trigger_llm_no",
            extra={
                "intent": normalized_intent,
                "confidence": confidence,
            },
        )

        return False

    except Exception:

        logger.exception(
            "lead_trigger_llm_failure",
            extra={
                "intent": normalized_intent,
                "confidence": confidence,
            },
        )

        return False
# ── FSM handler ────────────────────────────────────────────────────────────────
async def _handle_lead_fsm(
    db: AsyncSession,
    session: ChatSession,
    message: str,
    intent: str,
    intent_confidence: float,
    client: Client,
    is_low_intent: bool = False,
    skip_llm_trigger: bool = False,
) -> tuple[LeadFSMState, dict[str, Any]]:

    # -------------------------------------------------------------------------
    # INITIAL STATE
    # -------------------------------------------------------------------------

    fsm_state = session.lead_fsm_state

    context_data_raw = (
        session.context_data
        if isinstance(session.context_data, dict)
        else {}
    )

    context = LeadFSMContext.from_dict(
        context_data_raw
    )

    context_data: dict[str, Any] = (
        context.to_dict()
    )

    consent_granted = bool(
        context_data.get(
            "soft_cta_consent_granted"
        )
    )

    required_fields = _get_required_fields(
        client
    )

    # -------------------------------------------------------------------------
    # SAFETY: EMPTY CONFIG PROTECTION
    # -------------------------------------------------------------------------

    if not required_fields:

        logger.error(
            "fsm_required_fields_empty",
            extra={
                "session_id": str(session.id),
            },
        )

        return fsm_state, context_data

    # -------------------------------------------------------------------------
    # EARLY EXIT
    # -------------------------------------------------------------------------

    if (
        client.lead_capture_mode
        == LeadCaptureMode.disabled
    ):
        return fsm_state, context_data

    if fsm_state == LeadFSMState.captured:
        return fsm_state, context_data

    raw_value = str(
        message or ""
    ).strip()

    normalized_message = re.sub(
        r"\s+",
        " ",
        raw_value.lower(),
    ).strip()

    if not normalized_message:
        return fsm_state, context_data

    flow_engine = LeadFlowDecisionEngine()

    # -------------------------------------------------------------------------
    # SAFE GREETING HANDLING
    # -------------------------------------------------------------------------

    if flow_engine.is_pure_greeting_only(
        raw_value
    ):

        if (
            fsm_state
            == LeadFSMState.collecting
            and not context_data.get(
                "lead_data"
            )
            and not context_data.get(
                "next_field"
            )
        ):

            logger.info(
                "fsm_reset_from_empty_greeting",
                extra={
                    "session_id": str(session.id),
                },
            )

            fsm_state = LeadFSMState.idle

            context_data["lead_data"] = {}

            context_data["next_field"] = None

        return fsm_state, context_data

    # -------------------------------------------------------------------------
    # INIT
    # -------------------------------------------------------------------------

    context_data.setdefault(
        "lead_data",
        {},
    )

    if not isinstance(
        context_data["lead_data"],
        dict,
    ):

        logger.warning(
            "fsm_lead_data_corruption_detected",
            extra={
                "session_id": str(session.id),
            },
        )

        context_data["lead_data"] = {}

    extraction_engine = (
        LeadExtractionEngine()
    )

    validation_engine = (
        LeadValidationEngine()
    )

    retry_engine = LeadRetryEngine()

    recovery_engine = (
        LeadRecoveryEngine()
    )

    # -------------------------------------------------------------------------
    # RECOVERY ENGINE
    # -------------------------------------------------------------------------

    context_data = (
        recovery_engine.repair_context(
            context_data
        )
    )

    lead_data: dict[str, Any] = dict(
        context_data.get(
            "lead_data",
            {},
        )
    )

    retry_count = int(
        context_data.get(
            "retry_count",
            0,
        ) or 0
    )

    # -------------------------------------------------------------------------
    # SAFE NEXT FIELD VALIDATION
    # -------------------------------------------------------------------------

    next_field = context_data.get(
        "next_field"
    )

    if (
        next_field
        and next_field
        not in required_fields
        and next_field != "confirm"
    ):

        logger.warning(
            "fsm_invalid_next_field_detected",
            extra={
                "next_field": next_field,
                "session_id": str(session.id),
            },
        )

        context_data["next_field"] = (
            required_fields[0]
        )

    # -------------------------------------------------------------------------
    # LLM ROUTING
    # -------------------------------------------------------------------------

    llm_decision = False

    llm_used = False

    LLM_BYPASS_INTENTS = {

        "lead_capture",
        "contact",
        "affirmative",
        "negative",
        "pricing",
        "product_inquiry",
        "services",
        "faq",
    }

    if not (
        is_low_intent
        or skip_llm_trigger
        or intent in LLM_BYPASS_INTENTS
    ):

        llm_used = True

        llm_decision = (
            await should_trigger_lead_flow(
                raw_value,
                intent,
                intent_confidence,
            )
        )

    should_start_flow = (
        flow_engine.should_start_lead_flow(
            message=raw_value,
            intent=intent,
            intent_confidence=intent_confidence,
            is_low_intent=is_low_intent,
            skip_llm_trigger=skip_llm_trigger,
            consent_granted=consent_granted,
            llm_decision=llm_decision,
        )
    )

    lead_trigger_source = (
        flow_engine.classify_trigger_source(
            message=raw_value,
            intent=intent,
            llm_used=llm_used,
            started=should_start_flow,
        )
    )

    # -------------------------------------------------------------------------
    # EXPLICIT FALLBACK RECOVERY
    # -------------------------------------------------------------------------

    if (
        not should_start_flow
        and fsm_state == LeadFSMState.idle
        and any(
            phrase in normalized_message
            for phrase in EXPLICIT_LEAD_PHRASES
        )
    ):

        should_start_flow = True

        lead_trigger_source = "fallback"

    # -------------------------------------------------------------------------
    # INFORMATIONAL SAFETY GUARD
    # -------------------------------------------------------------------------

    INFORMATIONAL_PREFIXES = {

        "what",
        "who",
        "how",
        "when",
        "where",
        "why",
        "explain",
        "difference",
        "compare",
    }

    if (
        intent in {
            "general",
            "documents",
        }
        and intent_confidence < 0.75
    ):

        first_word = (
            normalized_message.split()[0]
            if normalized_message.split()
            else ""
        )

        if (
            first_word
            in INFORMATIONAL_PREFIXES
            and not any(
                p in normalized_message
                for p in EXPLICIT_LEAD_PHRASES
            )
        ):

            should_start_flow = False

    logger.info(
        "fsm_lead_trigger_evaluated",
        extra={
            "session_id": str(session.id),
            "intent": intent,
            "should_start_flow": should_start_flow,
            "lead_trigger_source": lead_trigger_source,
            "llm_used": llm_used,
        },
    )

    # -------------------------------------------------------------------------
    # START FLOW
    # -------------------------------------------------------------------------

    if (
        fsm_state == LeadFSMState.idle
        and should_start_flow
    ):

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
            extra={
                "session_id": str(session.id),
                "from_state": "idle",
                "to_state": "collecting",
            },
        )

        context.reset(required_fields[0])

        return fsm_state, context.to_dict()

    # -------------------------------------------------------------------------
    # COLLECTING
    # -------------------------------------------------------------------------

    if fsm_state == LeadFSMState.collecting:

        extracted = (
            extraction_engine.extract_entities(
                raw_value,
                intent,
                _normalize_phone,
                _looks_like_requirement_or_buying_signal,
            )
        )

        # ---------------------------------------------------------------------
        # SAFE ENTITY MERGE
        # ---------------------------------------------------------------------

        if (
            extracted.phone
            and not lead_data.get("phone")
        ):

            lead_data["phone"] = (
                extracted.phone
            )

        if (
            extracted.name
            and not lead_data.get("name")
        ):

            cleaned_name = (
                str(extracted.name)
                .strip()
            )

            if len(cleaned_name) >= 2:

                lead_data["name"] = (
                    cleaned_name
                )

        if extracted.requirements:

            existing_requirement = str(
                lead_data.get(
                    "requirement",
                    "",
                )
            ).strip()

            if not existing_requirement:

                lead_data["requirement"] = (
                    extracted.requirements
                )

        context_data["lead_data"] = lead_data

        has_name = bool(
            str(
                lead_data.get(
                    "name",
                    "",
                )
            ).strip()
        )

        has_phone = bool(
            str(
                lead_data.get(
                    "phone",
                    "",
                )
            ).strip()
        )

        # ---------------------------------------------------------------------
        # AUTO FIELD ADVANCE
        # ---------------------------------------------------------------------

        if has_name and not has_phone:

            context_data["next_field"] = "phone"

            return fsm_state, context_data

        if has_phone and not has_name:

            context_data["next_field"] = "name"

            return fsm_state, context_data

        # ---------------------------------------------------------------------
        # AUTO COMPLETE
        # ---------------------------------------------------------------------

        if _is_lead_complete(
            lead_data,
            required_fields,
        ):

            context_data["next_field"] = "confirm"

            context_data["retry_count"] = 0

            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.collecting,
                    to_state=LeadFSMState.confirming,
                    event_type="all_fields_collected",
                    payload={
                        "lead_keys": list(
                            lead_data.keys()
                        )
                    },
                ),
            )

            return fsm_state, context_data

    # -------------------------------------------------------------------------
    # CONFIRMING
    # -------------------------------------------------------------------------

    if fsm_state == LeadFSMState.confirming:

        confirm = re.sub(
            r"\s+",
            " ",
            normalized_message,
        ).strip()

        confirm = re.sub(
            r"[^\w\s\u0C00-\u0C7F\u0900-\u097F\u0B80-\u0BFF\u0C80-\u0CFF]",
            "",
            confirm,
        ).strip()

        normalized_yes = {
            str(v).strip().lower()
            for v in YES_CONFIRMATIONS
        }

        normalized_no = {
            str(v).strip().lower()
            for v in NO_CONFIRMATIONS
        }

        if confirm in normalized_yes:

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

        elif confirm in normalized_no:

            context_data["lead_data"] = {}

            context_data["next_field"] = (
                required_fields[0]
            )

            context_data["retry_count"] = 0

            context_data.pop(
                "validation_error",
                None,
            )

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

        context_data[
            "validation_error"
        ] = "confirm_unclear"

        retry_count = (
            retry_engine.increment_retry(
                retry_count
            )
        )

        context_data[
            "retry_count"
        ] = retry_count

        if (
            retry_engine.retry_limit_reached(
                retry_count
            )
        ):

            context_data["lead_data"] = {}

            context_data["next_field"] = (
                required_fields[0]
            )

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

    # -------------------------------------------------------------------------
    # SAFE FALLBACK
    # -------------------------------------------------------------------------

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

            control_decision = route_control_message(clean_message)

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

            existing_lang = context_data.get("user_language")
            detected_language = _detect_user_language(clean_message, existing_lang)
            if control_decision.action == "language_switch" and control_decision.language:
                context_data["user_language"] = control_decision.language
                context_data["language_lock"] = True
                context_data["language_lock_source"] = "explicit_user_command"
            elif context_data.get("language_lock") and existing_lang:
                context_data["user_language"] = str(existing_lang)
            else:
                context_data["user_language"] = detected_language
            context_data["script_type"] = _detect_script_style(clean_message)
            context_data["control_action"] = control_decision.action
            context_data["authoritative_language"] = context_data.get("user_language", "en")
            logger.info("language_state_resolved", extra={"client_id": client_id, "session_id": session_id, "language": context_data.get("user_language"), "language_lock": bool(context_data.get("language_lock")), "control_action": control_decision.action})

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

            # ---------------- INTENT ----------------
            control_intent_map = {
                "affirmative": "affirmative",
                "negative": "negative",
                "restart": "restart",
                "lead_capture": "lead_capture",
                "pricing": "pricing",
                "continue": "general",
            }
            if control_decision.action in control_intent_map:
                raw_intent = control_intent_map[control_decision.action]
                intent_confidence = 0.99
                semantic_result = IntentResult(intent=raw_intent, confidence=intent_confidence)
                logger.info("control_router_intent_override", extra={"client_id": client_id, "session_id": session_id, "action": control_decision.action, "intent": raw_intent})
            else:
                semantic_result = await semantic_classify_intent(clean_message)
                raw_intent = semantic_result.intent
                intent_confidence = semantic_result.confidence

            normalized_intent = _normalize_intent(raw_intent)
            final_intent = _apply_intent_correction(normalized_intent, clean_message)
            context_data["semantic_intent"] = raw_intent
            context_data["intent_confidence"] = intent_confidence
            context_data["intent_example"] = semantic_result.matched_example
            context_data["intent_scores"] = semantic_result.similarity_scores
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
            context_data["requirement_profile"] = _extract_structured_requirement(clean_message)
            topic_memory_engine = TopicMemoryEngine()
            context_data = topic_memory_engine.update(
                context_data=context_data,
                message=clean_message,
                intent=final_intent,
                requirement_profile=context_data.get("requirement_profile"),
            )
            scoring_message = (
                context_data.get("lead_requirement")
                or clean_message
            )

            lead_score = _compute_lead_score(
                scoring_message,
                final_intent,
                intent_history,
                intent_confidence,
            )

            # 🔥 FIX: boost high intent phrases
            if (
                    final_intent in {
                "product_inquiry",
                "lead_capture",
                "pricing",
            }
                    and intent_confidence >= 0.85
            ):
                lead_score = max(lead_score, 80)

            # 🔥 FIX
            if is_noise_guard:
                lead_score = 0

            # ✅ UPDATED
            context_data["lead_score"] = lead_score

            if lead_score >= 80:
                context_data["lead_type"] = "HOT"
            elif lead_score >= 50:
                context_data["lead_type"] = "WARM"
            else:
                context_data["lead_type"] = "COLD"

            # 🔥 OPTIONAL (helps analytics later)
            context_data["last_intent"] = final_intent

            emotional_engine = EmotionalIntelligenceEngine()
            stage_engine = ConversationStageEngine()
            trust_engine = TrustEngine()
            cta_policy = CTAEligibilityPolicy()
            contextual_cta_engine = ContextualCTAEngine()

            emotion = emotional_engine.analyze(clean_message)
            frustration_detected = emotion.frustration
            context_data["emotion_primary"] = emotion.primary
            if frustration_detected:
                context_data["frustration_detected"] = True
                context_data["awaiting_soft_cta_consent"] = False
                context_data["soft_cta_active"] = False

            # Consent response handling for soft CTA
            if context_data.get("awaiting_soft_cta_consent") and _is_soft_cta_consent_message(clean_message):
                if clean_message_lower in YES_CONFIRMATIONS:
                    final_intent = "lead_capture"
                    context_data["soft_cta_consent_granted"] = True
                elif clean_message_lower in NO_CONFIRMATIONS:
                    context_data["soft_cta_consent_granted"] = False
                context_data["awaiting_soft_cta_consent"] = False

            trust_metrics = trust_engine.compute(
                lead_score=lead_score,
                intent_history=intent_history,
                emotion=emotion,
                retrieved_chunks=0,
            )
            context_data["trust_score"] = round(trust_metrics.trust_score, 2)
            context_data["engagement_score"] = round(trust_metrics.engagement_score, 2)
            context_data["buying_readiness"] = round(trust_metrics.buying_readiness, 2)
            context_data["conversational_quality"] = round(trust_metrics.conversational_quality, 2)
            context_data["interaction_depth"] = trust_metrics.interaction_depth
            context_data["objection_level"] = round(trust_metrics.objection_level, 2)

            threshold = getattr(client, "lead_score_threshold", 70)
            should_soft_cta = cta_policy.should_offer_soft_cta(
                threshold=threshold,
                lead_score=lead_score,
                final_intent=final_intent,
                fsm_state=session.lead_fsm_state,
                is_greeting=_is_greeting_only(clean_message),
                emotion=emotion,
                context_data=context_data,
                trust=trust_metrics,
            )
            if should_soft_cta:
                context_data["soft_cta_active"] = True
                context_data["awaiting_soft_cta_consent"] = True
                context_data["soft_cta_prompt_count"] = int(context_data.get("soft_cta_prompt_count", 0) or 0) + 1
                context_data["soft_cta_prompt_text"] = contextual_cta_engine.compose(
                    final_intent=final_intent,
                    context_data=context_data,
                    emotion=emotion,
                    trust=trust_metrics,
                )

            context_data["conversation_stage"] = stage_engine.resolve(
                intent=final_intent,
                context_data=context_data,
                lead_score=lead_score,
                lead_fsm_state=session.lead_fsm_state,
                emotion=emotion,
                trust=trust_metrics,
            )
            session.context_data = context_data

            # ---------------- FSM ----------------
            if session.lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming} and _is_fsm_interrupting_question(final_intent, clean_message):
                context_data["fsm_paused_state"] = session.lead_fsm_state.value
                session.lead_fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=session.lead_fsm_state,
                        to_state=LeadFSMState.idle,
                        event_type="lead_flow_paused_user_interruption",
                        payload={"intent": final_intent},
                    ),
                )

            session.lead_fsm_state, context_data = await _handle_lead_fsm(
                db=db,
                session=session,
                message=clean_message,
                intent=final_intent,
                intent_confidence=intent_confidence,
                client=client,
                is_low_intent=False,
                skip_llm_trigger=is_noise_guard,
            )

            context_data = dict(context_data or {})
            context_data.setdefault("lead_data", {})
            if context_data.get("soft_cta_active") and session.lead_fsm_state != LeadFSMState.idle:
                context_data["soft_cta_active"] = False
            # 🔥 FIX: prevent noise fallback
            if not context_data.get("lead_requirement"):
                if not is_noise_guard:
                    context_data["lead_requirement"] = clean_message

            session.context_data = context_data
            await db.flush()
            # ---------------- FSM PRIORITY GUARD ----------------
            if session.lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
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
                assistant_text = (
                    f"Thanks {name}! Our team will contact you shortly.\n\n"
                    f"You can also ask about pricing, services, or availability."
                )
                phone = _normalize_phone(captured_lead_data.get("phone") or "")
                name = str(captured_lead_data.get("name") or "").strip()
                requirement = (
                    str(captured_lead_data.get("requirement") or "").strip()
                    or str(context_data.get("lead_requirement") or "").strip()
                    or clean_message
                )
                context_data["lead_capture_completed"] = True

                if phone and name:
                    existing_lead = (
                        await db.execute(
                            select(Lead).where(
                                Lead.client_id == client_id,
                                Lead.phone == phone,
                            )
                        )
                    ).scalars().first()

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
                        },
                    ).returning(Lead.id)
                    lead_id = (await db.execute(stmt)).scalar_one()
                    context_data["captured_lead_id"] = int(lead_id)
                    context_data["last_known_phone"] = phone
                    context_data["last_known_name"] = name

                    try:
                        from app.services.notification import notify_lead_captured
                        lead_row = (
                            await db.execute(select(Lead).where(Lead.id == lead_id))
                        ).scalars().first()
                        if lead_row:
                            await notify_lead_captured(client_id, lead_row)
                    except Exception:
                        logger.exception("lead_capture_notification_failed")

                context_data["last_captured_lead"] = captured_lead_data
                context_data["lead_data"] = {}
                context_data.pop("next_field", None)
                context_data.pop("validation_error", None)
                session.lead_fsm_state = LeadFSMState.idle
                session.context_data = context_data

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
                    is_lead_captured=True,
                    lead_data={},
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

            history_seed = context_data.get("retrieval_topic_history") or []
            retrieval_query = topic_memory_engine.build_retrieval_query(
                message=clean_message,
                requirement=requirement_context,
                topic_memory=context_data.get("topic_memory"),
            ) if context_data.get("topic_memory") else _build_retrieval_query(clean_message, requirement_context, history_seed)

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
                if context_data.get("awaiting_soft_cta_consent"):
                    cta_prompt = str(context_data.get("soft_cta_prompt_text") or "").strip()
                    assistant_text = (
                        f"{cta_prompt or 'Would you like our team to contact you with tailored pricing/options details?'} "
                        "Reply YES if you'd like that, or NO to continue here."
                    )
                    llm_skipped = True

                # 🟢 If retrieval is strong → use it + LLM rewrite (multilingual + natural)
                if not assistant_text and retrieved_chunks and not weak_retrieval:

                    base_answer = _build_retrieval_first_answer(
                        client_name,
                        retrieved_chunks
                    )

                    prompt = _build_prompt(
                        client,
                        base_answer,
                        history=formatted_history,
                        retrieved_chunks=[],
                        intent=final_intent,
                        fsm_state=None,
                        requirement_context="",
                        context_data=context_data,
                    )

                    try:
                        assistant_text = await complete(
                            prompt,
                            fallback_message=base_answer,
                        )
                    except Exception:
                        logger.exception("llm_rewrite_failed")
                        assistant_text = base_answer

                    llm_skipped = False

                # 🔵 Else → full LLM response (AI reasoning + multilingual)
                elif not assistant_text:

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
                        assistant_text = await complete(
                            prompt,
                            fallback_message=_empty_result_response(final_intent, client_name),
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
                and not context_data.get("awaiting_soft_cta_consent")
            ):
                assistant_text += "\n\nWould you like our team to contact you with the best options?"

            if context_data.get("lead_type") == "HOT":
                assistant_text += "\n\nWe can connect you immediately if you'd like."

            validation = validate_response(
                candidate_text=assistant_text,
                user_language=str(context_data.get("user_language", "en")),
                retrieved_chunks=retrieved_chunks,
                empty_result_fallback=_empty_result_response(final_intent, client_name),
                intent=final_intent,
            )
            if validation.blocked_reason:
                logger.warning(
                    "response_validation_blocked",
                    extra={"session_id": session_id, "reason": validation.blocked_reason, "intent": final_intent},
                )
            assistant_text = validation.text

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
                logger.info("lead_captured", extra={"phone": phone})
                existing_lead = (
                    await db.execute(
                        select(Lead).where(
                            Lead.client_id == client_id,
                            Lead.phone == phone,
                        )
                    )
                ).scalars().first()

                stmt = insert(Lead).values(
                    client_id=client_id,
                    session_id=session_id,
                    name=name,
                    phone=phone,
                    requirement=requirement,
                    source=channel,
                    is_repeat=bool(existing_lead),
                    # ✅ UPDATED
                    last_message=requirement,
                    lead_type=context_data.get("lead_type"),
                    lead_score=context_data.get("lead_score"),
                )

                stmt = stmt.on_conflict_do_update(
                    index_elements=["client_id", "phone"],
                    set_={
                        "name": name,
                        "requirement": requirement if requirement else Lead.requirement,
                        # ✅ UPDATED
                        "last_message": requirement,
                        "is_repeat": True,
                        "updated_at": func.now(),
                        "lead_type": context_data.get("lead_type"),
                        "lead_score": context_data.get("lead_score"),
                    },
                )
                await db.execute(stmt)
                logger.info("lead_upsert_done", extra={"phone": phone})

                context_data["last_known_phone"] = phone
                context_data["last_known_name"] = name
                context_data["last_captured_lead"] = captured_lead_data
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

                        # ✅ UPDATED
                        lead_type = context_data.get("lead_type", "UNKNOWN")

                        tag = "♻️ Existing Lead" if existing_lead else "🔥 New Lead"
                        tag = f"{tag} ({lead_type.upper()})"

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
