PROPERTY_SEARCH_FLOW = {
        # =====================================================
        # REAL ESTATE FLOW
        # =====================================================
        "business_category": "real_estate",

        "flow_name": "property_search_flow",

        "flow_type": "guided",

        "version": 1,

        "display_name": "Property Search Flow",

        "description": (
            "Guided property search and site visit qualification flow."
        ),

        "trigger_quick_actions": [
            "Available Properties",
            "Price Details",
            "Book Site Visit",
        ],

        "trigger_intent_types": [
            "property_search",
            "property_enquiry",
            "site_visit",
            "price_enquiry",
        ],

        "trigger_keywords": [
            "buy",
            "sell",
            "rent",
            "property",
            "apartment",
            "villa",
            "plot",
            "commercial",
            "flat",
            "2bhk",
            "3bhk",
            "price",
            "loan",
            "brochure",
            "location",
            "investment",
            "site visit",
            "real estate",
        ],

        "steps": [
            {
                "step_number": 1,
                "field_name": "property_type",
                "question_key": "real_estate_property_type",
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
                "field_name": "budget",
                "question_key": "real_estate_budget",
                "required": True,
            },
            {
                "step_number": 3,
                "field_name": "location",
                "question_key": "real_estate_location",
                "required": True,
            },
            {
                "step_number": 4,
                "field_name": "purpose",
                "question_key": "real_estate_purpose",
                "required": True,
                "options": [
                    "Buy",
                    "Rent",
                    "Investment",
                ],
            },
            {
                "step_number": 5,
                "field_name": "site_visit_required",
                "question_key": "real_estate_site_visit",
                "required": False,
                "options": [
                    "Yes",
                    "No",
                ],
            },
        ],

        "total_steps": 5,

        "greeting_message": "flow_greeting_real_estate",

        "completion_message": "flow_complete_real_estate",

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