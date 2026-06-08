LOAN_ASSISTANCE_FLOW = {
    # =====================================================
    # REAL ESTATE - LOAN ASSISTANCE FLOW
    # =====================================================

    "business_category": "real_estate",

    "flow_name": "loan_assistance_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Home Loan Assistance Flow",

    "description": (
        "Guided home loan qualification and financing assistance flow."
    ),

    "trigger_quick_actions": [
        "Loan Assistance",
    ],

    "trigger_intent_types": [
        "loan_assistance",
        "home_loan",
        "property_finance",
    ],

    "trigger_keywords": [
        "loan",
        "home loan",
        "housing loan",
        "emi",
        "bank loan",
        "finance",
        "property loan",
        "interest rate",
        "down payment",
        "mortgage",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "property_type",
            "question_key": "loan_property_type",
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
            "field_name": "property_budget",
            "question_key": "loan_property_budget",
            "required": True,
        },
        {
            "step_number": 3,
            "field_name": "employment_type",
            "question_key": "loan_employment_type",
            "required": True,
            "options": [
                "Salaried",
                "Business Owner",
                "Self Employed",
                "Professional",
            ],
        },
        {
            "step_number": 4,
            "field_name": "monthly_income",
            "question_key": "loan_monthly_income",
            "required": True,
        },
        {
            "step_number": 5,
            "field_name": "loan_amount_required",
            "question_key": "loan_amount_required",
            "required": True,
        },
        {
            "step_number": 6,
            "field_name": "existing_loans",
            "question_key": "loan_existing_loans",
            "required": False,
            "options": [
                "Yes",
                "No",
            ],
        },
    ],

    "total_steps": 6,

    "greeting_message": "flow_greeting_loan_assistance",

    "completion_message": "flow_complete_loan_assistance",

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

    "priority": 2,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}