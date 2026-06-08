APPOINTMENT_BOOKING_FLOW = {
    # =====================================================
    # HOSPITAL - APPOINTMENT BOOKING FLOW
    # =====================================================

    "business_category": "hospital",

    "flow_name": "appointment_booking_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Appointment Booking Flow",

    "description": (
        "Guided doctor consultation and appointment booking flow."
    ),

    "trigger_quick_actions": [
        "Book Appointment",
        "Find Doctor",
    ],

    "trigger_intent_types": [
        "appointment",
        "doctor_search",
        "consultation",
        "doctor_booking",
    ],

    "trigger_keywords": [
        "doctor",
        "appointment",
        "hospital",
        "consultation",
        "specialist",
        "checkup",
        "treatment",
        "doctor visit",
        "clinic",
        "health",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "department",
            "question_key": "hospital_department",
            "required": True,
            "input_type": "select",
            "dynamic_source": "departments",
        },
        {
            "step_number": 2,
            "field_name": "doctor_preference",
            "question_key": "hospital_doctor_preference",
            "required": False,
        },
        {
            "step_number": 3,
            "field_name": "patient_type",
            "question_key": "hospital_patient_type",
            "required": True,
            "options": [
                "Self",
                "Family Member",
                "Child",
                "Senior Citizen",
            ],
        },
        {
            "step_number": 4,
            "field_name": "consultation_mode",
            "question_key": "hospital_consultation_mode",
            "required": True,
            "options": [
                "Hospital Visit",
                "Video Consultation",
                "Phone Consultation",
            ],
        },
        {
            "step_number": 5,
            "field_name": "appointment_date",
            "question_key": "hospital_appointment_date",
            "required": True,
        },
        {
            "step_number": 6,
            "field_name": "appointment_time",
            "question_key": "hospital_appointment_time",
            "required": True,
            "options": [
                "Morning",
                "Afternoon",
                "Evening",
            ],
        },
    ],

    "total_steps": 6,

    "greeting_message": "flow_greeting_hospital",

    "completion_message": "flow_complete_hospital",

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

    "priority": 1,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}