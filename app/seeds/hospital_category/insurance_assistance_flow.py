INSURANCE_ASSISTANCE_FLOW = {
    # =====================================================
    # HOSPITAL - INSURANCE ASSISTANCE FLOW
    # =====================================================

    "business_category": "hospital",

    "flow_name": "insurance_assistance_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Insurance Assistance Flow",

    "description":
        "Guided insurance eligibility and cashless treatment enquiry flow.",

    "trigger_quick_actions": [
        "Insurance Help",
    ],

    "trigger_intent_types": [
        "insurance_support",
        "cashless_treatment",
        "insurance_eligibility",
        "tpa_support",
    ],

    "trigger_keywords": [
        "insurance",
        "cashless",
        "health insurance",
        "mediclaim",
        "claim",
        "coverage",
        "tpa",
        "star health",
        "niva bupa",
        "care health",
        "medi assist",
        "aarogyasri",
        "cghs",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "insurance_provider",
            "question_key": "insurance_provider",
            "required": True,
            "input_type": "select",
            "dynamic_source": "insurance_providers",
        },
        {
            "step_number": 2,
            "field_name": "insurance_type",
            "question_key": "insurance_type",
            "required": True,
            "options": [
                "Individual Policy",
                "Family Floater",
                "Corporate Insurance",
                "Government Scheme",
            ],
        },
        {
            "step_number": 3,
            "field_name": "service_required",
            "question_key": "insurance_service_required",
            "required": True,
            "options": [
                "Cashless Treatment",
                "Pre Authorization",
                "Claim Assistance",
                "Coverage Verification",
            ],
        },
        {
            "step_number": 4,
            "field_name": "patient_status",
            "question_key": "insurance_patient_status",
            "required": True,
            "options": [
                "Planned Admission",
                "Emergency",
                "Outpatient Consultation",
            ],
        },
        {
            "step_number": 5,
            "field_name": "hospital_visit_required",
            "question_key": "insurance_hospital_visit",
            "required": False,
            "options": [
                "Yes",
                "No",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_insurance_assistance",

    "completion_message":
        "flow_complete_insurance_assistance",

    "fallback_message":
        "fallback_general",

    "auto_trigger_lead_capture": True,

    "required_lead_fields": [
        "name",
        "phone",
    ],

    "supported_languages": [
        "en", "te", "hi",
        "ta", "kn", "ml",
        "bn", "mr", "gu", "pa",
    ],

    "priority": 5,

    "is_recommended": False,

    "is_active": True,

    "is_system_template": True,
}