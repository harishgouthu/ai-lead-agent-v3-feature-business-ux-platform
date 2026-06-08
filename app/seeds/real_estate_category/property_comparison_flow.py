PROPERTY_COMPARISON_FLOW = {
    # =====================================================
    # REAL ESTATE - PROPERTY COMPARISON FLOW
    # =====================================================

    "business_category": "real_estate",

    "flow_name": "property_comparison_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Property Comparison Flow",

    "description": (
        "Guided property comparison and buyer preference qualification flow."
    ),

    "trigger_quick_actions": [
        "Compare Properties",
    ],

    "trigger_intent_types": [
        "property_comparison",
        "compare_properties",
        "property_evaluation",
    ],

    "trigger_keywords": [
        "compare",
        "comparison",
        "best property",
        "which property",
        "apartment comparison",
        "villa comparison",
        "plot comparison",
        "property comparison",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "property_type",
            "question_key": "comparison_property_type",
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
            "question_key": "comparison_location",
            "required": True,
        },
        {
            "step_number": 3,
            "field_name": "budget_range",
            "question_key": "comparison_budget",
            "required": True,
        },
        {
            "step_number": 4,
            "field_name": "priority_factor",
            "question_key": "comparison_priority",
            "required": True,
            "options": [
                "Price",
                "Location",
                "Amenities",
                "Investment Potential",
                "Loan Eligibility",
            ],
        },
        {
            "step_number": 5,
            "field_name": "site_visit_interest",
            "question_key": "comparison_site_visit",
            "required": False,
            "options": [
                "Yes",
                "No",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message": "flow_greeting_property_comparison",

    "completion_message": "flow_complete_property_comparison",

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

    "priority": 4,

    "is_recommended": False,

    "is_active": True,

    "is_system_template": True,
}