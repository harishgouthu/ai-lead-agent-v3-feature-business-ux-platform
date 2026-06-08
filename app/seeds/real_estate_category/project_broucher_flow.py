PROJECT_BROCHURE_FLOW = {
    # =====================================================
    # REAL ESTATE - PROJECT BROCHURE FLOW
    # =====================================================

    "business_category": "real_estate",

    "flow_name": "project_brochure_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Project Brochure Flow",

    "description": (
        "Guided brochure request and project information qualification flow."
    ),

    "trigger_quick_actions": [
        "Project Brochure",
    ],

    "trigger_intent_types": [
        "project_brochure",
        "brochure_request",
        "project_information",
    ],

    "trigger_keywords": [
        "brochure",
        "project brochure",
        "project details",
        "floor plan",
        "master plan",
        "amenities",
        "project information",
        "layout",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "property_type",
            "question_key": "brochure_property_type",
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
            "question_key": "brochure_location",
            "required": True,
        },
        {
            "step_number": 3,
            "field_name": "budget_range",
            "question_key": "brochure_budget",
            "required": False,
        },
        {
            "step_number": 4,
            "field_name": "brochure_delivery",
            "question_key": "brochure_delivery_method",
            "required": True,
            "options": [
                "WhatsApp",
                "Email",
                "Both",
            ],
        },
    ],

    "total_steps": 4,

    "greeting_message": "flow_greeting_project_brochure",

    "completion_message": "flow_complete_project_brochure",

    "fallback_message": "fallback_real_estate",

    "auto_trigger_lead_capture": True,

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

    "priority": 3,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}