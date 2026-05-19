import re

from app.services.policies.lead_policy import looks_like_requirement_or_buying_signal


def apply_intent_correction(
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
            looks_like_requirement_or_buying_signal(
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

            if looks_like_requirement_or_buying_signal(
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

    if looks_like_requirement_or_buying_signal(
        normalized_message
    ):
        return "product_inquiry"

    # ---------------------------------------------------------
    # FINAL SAFE FALLBACK
    # ---------------------------------------------------------

    return "general"