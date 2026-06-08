SITE_VISIT_FLOW = {
        # =====================================================
        # SITE VISIT FLOW
        # =====================================================
        "business_category": "real_estate",

        "flow_name": "site_visit_flow",

        "flow_type": "guided",

        "version": 1,

        "display_name": "Site Visit Booking Flow",

        "description": (
            "Guided site visit scheduling and property viewing qualification flow."
        ),

        "trigger_quick_actions": [
            "Book Site Visit",
        ],

        "trigger_intent_types": [
            "site_visit",
            "property_visit",
            "property_viewing",
        ],

        "trigger_keywords": [
            "site visit",
            "visit property",
            "property visit",
            "schedule visit",
            "book visit",
            "see property",
            "show property",
        ],

        "steps": [
            {
                "step_number": 1,
                "field_name": "property_type",
                "question_key": "site_visit_property_type",
                "required": True,
                "options": [
                    "Apartment",
                    "Villa",
                    "Plot",
                    "Commercial",
                ],
            },
            {
                "step_number": 2,
                "field_name": "preferred_location",
                "question_key": "site_visit_location",
                "required": True,
            },
            {
                "step_number": 3,
                "field_name": "preferred_date",
                "question_key": "site_visit_date",
                "required": True,
            },
            {
                "step_number": 4,
                "field_name": "preferred_time",
                "question_key": "site_visit_time",
                "required": True,
                "options": [
                    "Morning",
                    "Afternoon",
                    "Evening",
                ],
            },
            {
                "step_number": 5,
                "field_name": "budget_range",
                "question_key": "site_visit_budget",
                "required": False,
            },
        ],

        "total_steps": 5,

        "greeting_message": "flow_greeting_site_visit",

        "completion_message": "flow_complete_site_visit",

        "fallback_message": "fallback_real_estate",

        "auto_trigger_lead_capture": True,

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

        "priority": 1,

        "is_recommended": True,

        "is_active": True,

        "is_system_template": True,
    }