from __future__ import annotations

BUSINESS_TEMPLATE_SEEDS = [
    {
        # =====================================================
        # REAL ESTATE
        # =====================================================
        "category": "real_estate",

        "display_name": "Real Estate",

        "description":
            "Property sales, rentals, plots, villas and real estate enquiries.",

        "conversation_mode": "hybrid",

        "quick_actions": [
            "Buy Property",
            "Sell Property",
            "Rent Property",
            "Book Site Visit",
        ],

        "greeting_message": "greeting_real_estate",

        "lead_trigger_message":
            "lead_trigger_real_estate",

        "post_lead_message":
            "post_lead_real_estate",

        "fallback_message":
            "fallback_real_estate",

        "qualification_questions": [],

        "intent_keywords": [
            "buy",
            "sell",
            "rent",
            "property",
            "apartment",
            "villa",
            "plot",
            "commercial",
            "site visit",
            "real estate",
        ],

        "required_lead_fields": [
            "name",
            "phone",
        ],

        "supported_languages": [
            "en",
            "te",
            "hi",
            "ta",
            "kn",
            "ml",
            "bn",
            "mr",
            "gu",
            "pa",
        ],

        "default_system_prompt":
            (
                "You are a professional real estate assistant. "
                "Help users with property search, rentals, "
                "pricing, site visits and lead qualification."
            ),

        "bot_tone": "professional",

        "is_active": True,
    },

    {
        # =====================================================
        # HOSPITAL
        # =====================================================
        "category": "hospital",

        "display_name": "Hospital",

        "description":
            "Hospital appointments, doctors and healthcare enquiries.",

        "conversation_mode": "hybrid",

        "quick_actions": [
            "Book Appointment",
            "Find Doctor",
            "Departments",
            "Emergency Contact",
        ],

        "greeting_message":
            "greeting_hospital",

        "lead_trigger_message":
            "lead_trigger_hospital",

        "post_lead_message":
            "post_lead_hospital",

        "fallback_message":
            "fallback_general",

        "qualification_questions": [],

        "intent_keywords": [
            "doctor",
            "appointment",
            "consultation",
            "hospital",
            "health",
            "specialist",
            "treatment",
            "emergency",
            "checkup",
            "medical",
        ],

        "required_lead_fields": [
            "name",
            "phone",
            "department",
        ],

        "supported_languages": [
            "en",
            "te",
            "hi",
            "ta",
            "kn",
            "ml",
            "bn",
            "mr",
            "gu",
            "pa",
        ],

        "default_system_prompt":
            (
                "You are a professional hospital assistant. "
                "Help patients find doctors, departments, "
                "appointments and healthcare information."
            ),

        "bot_tone": "professional",

        "is_active": True,
    },

    {
        # =====================================================
        # EDUCATION
        # =====================================================
        "category": "education",

        "display_name": "Education",

        "description":
            "Course admissions, educational counselling and student enquiries.",

        "conversation_mode": "hybrid",

        "quick_actions": [
            "Admissions",
            "Courses",
            "Fees",
            "Placements",
        ],

        "greeting_message":
            "greeting_education",

        "lead_trigger_message":
            "lead_trigger_education",

        "post_lead_message":
            "post_lead_education",

        "fallback_message":
            "fallback_general",

        "qualification_questions": [],

        "intent_keywords": [
            "admission",
            "course",
            "college",
            "university",
            "education",
            "fees",
            "training",
            "placement",
            "scholarship",
            "apply",
        ],

        "required_lead_fields": [
            "name",
            "phone",
            "email",
        ],

        "supported_languages": [
            "en",
            "te",
            "hi",
            "ta",
            "kn",
            "ml",
            "bn",
            "mr",
            "gu",
            "pa",
        ],

        "default_system_prompt":
            (
                "You are a professional education counsellor. "
                "Help students with admissions, courses, fees, "
                "eligibility and career guidance."
            ),

        "bot_tone": "professional",

        "is_active": True,
    },
]