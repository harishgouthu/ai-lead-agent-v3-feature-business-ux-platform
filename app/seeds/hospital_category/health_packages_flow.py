HEALTH_PACKAGES_FLOW = {
    # =====================================================
    # HOSPITAL - HEALTH PACKAGE FLOW
    # =====================================================

    "business_category": "hospital",

    "flow_name": "health_package_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Health Package Flow",

    "description":
        "Guided health package enquiry and booking flow.",

    "trigger_quick_actions": [
        "Health Packages",
    ],

    "trigger_intent_types": [
        "health_package",
        "preventive_checkup",
        "health_screening",
        "master_health_checkup",
    ],

    "trigger_keywords": [
        "health package",
        "health checkup",
        "master health checkup",
        "executive checkup",
        "preventive health check",
        "diabetes package",
        "cardiac package",
        "women health package",
        "senior citizen package",
        "full body checkup",
        "screening",
        "wellness package",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "package_category",
            "question_key": "health_package_category",
            "required": True,
            "input_type": "select",
            "dynamic_source": "health_packages",
        },
        {
            "step_number": 2,
            "field_name": "patient_age_group",
            "question_key": "health_package_age_group",
            "required": True,
            "options": [
                "Below 18",
                "18-30",
                "31-45",
                "46-60",
                "Above 60",
            ],
        },
        {
            "step_number": 3,
            "field_name": "patient_gender",
            "question_key": "health_package_gender",
            "required": False,
            "options": [
                "Male",
                "Female",
                "Other",
            ],
        },
        {
            "step_number": 4,
            "field_name": "preferred_date",
            "question_key": "health_package_date",
            "required": True,
        },
        {
            "step_number": 5,
            "field_name": "fasting_required_confirmation",
            "question_key": "health_package_fasting",
            "required": False,
            "options": [
                "Yes",
                "No",
                "Need Guidance",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_health_package",

    "completion_message":
        "flow_complete_health_package",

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

    "priority": 4,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}