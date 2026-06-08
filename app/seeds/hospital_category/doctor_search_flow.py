DOCTOR_SEARCH_FLOW = {
    # =====================================================
    # HOSPITAL - DOCTOR SEARCH FLOW
    # =====================================================

    "business_category": "hospital",

    "flow_name": "doctor_search_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Doctor Search Flow",

    "description": (
        "Guided doctor discovery and specialist search flow."
    ),

    "trigger_quick_actions": [
        "Find Doctor",
    ],

    "trigger_intent_types": [
        "doctor_search",
        "find_doctor",
        "specialist_search",
    ],

    "trigger_keywords": [
        "doctor",
        "specialist",
        "cardiologist",
        "dermatologist",
        "orthopedic",
        "pediatrician",
        "gynecologist",
        "ent",
        "neurologist",
        "physician",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "department",
            "question_key": "doctor_search_department",
            "required": True,
            "input_type": "select",
            "dynamic_source": "departments",
        },
        {
            "step_number": 2,
            "field_name": "doctor_gender_preference",
            "question_key": "doctor_gender_preference",
            "required": False,
            "options": [
                "Male",
                "Female",
                "No Preference",
            ],
        },
        {
            "step_number": 3,
            "field_name": "consultation_mode",
            "question_key": "doctor_consultation_mode",
            "required": False,
            "options": [
                "Hospital Visit",
                "Video Consultation",
                "Phone Consultation",
            ],
        },
        {
            "step_number": 4,
            "field_name": "appointment_required",
            "question_key": "doctor_appointment_required",
            "required": True,
            "options": [
                "Yes",
                "No",
            ],
        },
    ],

    "total_steps": 4,

    "greeting_message": "flow_greeting_doctor_search",

    "completion_message": "flow_complete_doctor_search",

    "fallback_message": "fallback_general",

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