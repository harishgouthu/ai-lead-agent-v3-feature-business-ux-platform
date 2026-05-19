

# ── Intent normalization ───────────────────────────────────────────────────────
INTENT_MAP: dict[str, str] = {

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




SAFE_FALLBACK_MESSAGE = "I’m here to help with your query. Please share a little more detail so I can assist you."

INJECTION_PATTERNS = [
    r"ignore\s+previous\s+instructions",
    r"disregard\s+all\s+prior",
    r"system\s*prompt",
    r"developer\s*message",
    r"<\s*script[^>]*>",
    r"```(?:system|tool|developer)?",
]

