LAB_TEST_BOOKING_FLOW = {
    # =====================================================
    # HOSPITAL - LAB TEST BOOKING FLOW
    # =====================================================

    "business_category": "hospital",

    "flow_name": "lab_test_booking_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Lab Test Booking Flow",

    "description":
        "Guided lab test enquiry and booking flow.",

    "trigger_quick_actions": [
        "Lab Tests",
    ],

    "trigger_intent_types": [
        "lab_test",
        "diagnostic_test",
        "blood_test",
        "scan_booking",
    ],

    "trigger_keywords": [
        "lab",
        "blood test",
        "cbc",
        "sugar test",
        "thyroid",
        "vitamin",
        "scan",
        "mri",
        "ct scan",
        "xray",
        "test",
        "diagnostic",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "test_type",
            "question_key": "lab_test_type",
            "required": True,
        },
        {
            "step_number": 2,
            "field_name": "doctor_prescription_available",
            "question_key": "lab_prescription_available",
            "required": False,
            "options": [
                "Yes",
                "No",
            ],
        },
        {
            "step_number": 3,
            "field_name": "sample_collection_mode",
            "question_key": "lab_collection_mode",
            "required": True,
            "options": [
                "Hospital Visit",
                "Home Collection",
            ],
        },
        {
            "step_number": 4,
            "field_name": "preferred_date",
            "question_key": "lab_preferred_date",
            "required": True,
        },
        {
            "step_number": 5,
            "field_name": "preferred_time",
            "question_key": "lab_preferred_time",
            "required": False,
            "options": [
                "Morning",
                "Afternoon",
                "Evening",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_lab_test",

    "completion_message":
        "flow_complete_lab_test",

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

    "priority": 3,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}