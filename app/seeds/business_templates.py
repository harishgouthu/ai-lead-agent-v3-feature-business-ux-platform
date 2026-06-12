from __future__ import annotations

BUSINESS_TEMPLATE_SEEDS = [
    {
        # =====================================================
        # REAL ESTATE
        # =====================================================
        "category": "real_estate",

        "display_name": "Real Estate",

        "description":
            "Property search, pricing, site visits, loans and real estate enquiries.",

        "conversation_mode": "hybrid",

        "quick_actions": [
                {
                    "value": "Available Properties",
                    "translations": {}
                },
                {
                    "value": "Price Details",
                    "translations": {}
                },
                {
                    "value": "Book Site Visit",
                    "translations": {}
                },
                {
                    "value": "Location Details",
                    "translations": {}
                },
                {
                    "value": "Loan Assistance",
                    "translations": {}
                },
                {
                    "value": "Project Brochure",
                    "translations": {}
                },
                {
                    "value": "Talk To Agent",
                    "translations": {}
                }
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
                "price",
                "loan",
                "brochure",
                "location",
                "investment",
                "flat",
                "2bhk",
                "3bhk",
                "flat",
                "independent house",
                "gated community",
                "farm land",
                "resale",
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
            "Appointments, doctor search, lab tests, health packages and healthcare support.",

        "conversation_mode": "hybrid",

        "quick_actions": [
            "Book Appointment",
            "Find Doctor",
            "Lab Tests",
            "Health Packages",
            "Insurance Help",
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
            "lab",
            "blood test",
            "scan",
            "insurance",
            "cashless",
            "health package",
            "op",
            "outpatient",
            "icu",
            "cardiology",
            "orthopedic",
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
            "Admissions, courses, fees, scholarships, placements and student support enquiries.",

        "conversation_mode": "hybrid",

        "quick_actions": [
            "Admissions",
            "Courses",
            "Fee Structure",
            "Scholarships",
            "Placements",
            "Hostel",
            "Bus Facility",
            "Talk To Counselor",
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
                "hostel",
                "transport",
                "bus",
                "counselling",
                "counselor",
                "seat",
                "career",
                "intermediate",
                "btech",
                "mba",
                "mca",
                "diploma",
                "degree",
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