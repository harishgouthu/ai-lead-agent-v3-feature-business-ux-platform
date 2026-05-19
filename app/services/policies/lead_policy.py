import asyncio
import logging
import re

from app.services.llm import complete

logger = logging.getLogger(__name__)


def looks_like_requirement_or_buying_signal(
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

def compute_lead_score(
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

    if looks_like_requirement_or_buying_signal(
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
                "user_message": normalized_message,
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
                "user_message": normalized_message,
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
        and looks_like_requirement_or_buying_signal(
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
                "user_message": normalized_message,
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
