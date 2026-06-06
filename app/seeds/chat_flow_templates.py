from __future__ import annotations

CHAT_FLOW_TEMPLATE_SEEDS = [
    {
        # =====================================================
        # REAL ESTATE FLOW
        # =====================================================
        "business_category": "real_estate",

        "flow_name": "property_search_flow",

        "flow_type": "guided",

        "version": 1,

        "display_name": "Property Search Flow",

        "description":
            "Guided property qualification flow for buyers, sellers and renters.",

        "trigger_quick_actions": [
            "Buy Property",
            "Sell Property",
            "Rent Property",
        ],

        "trigger_intent_types": [
            "property_search",
            "buy_property",
            "rent_property",
        ],

        "trigger_keywords": [
            "buy",
            "sell",
            "rent",
            "villa",
            "plot",
            "apartment",
            "property",
        ],

        "steps": [
            {
                "step_number": 1,
                "field_name": "intent",
                "question_key": "real_estate_intent",
                "required": True,
                "options": [
                    "Buy Property",
                    "Sell Property",
                    "Rent Property",
                ],
            },
            {
                "step_number": 2,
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
                "step_number": 3,
                "field_name": "budget",
                "question_key": "real_estate_budget",
                "required": True,
            },
            {
                "step_number": 4,
                "field_name": "location",
                "question_key": "real_estate_location",
                "required": True,
            },
        ],

        "total_steps": 4,

        "greeting_message":
            "flow_greeting_real_estate",

        "completion_message":
            "flow_complete_real_estate",

        "fallback_message":
            "fallback_real_estate",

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

        "priority": 1,

        "is_active": True,

        "is_system_template": True,
    },

    {
        # =====================================================
        # HOSPITAL FLOW
        # =====================================================
        "business_category": "hospital",

        "flow_name": "appointment_booking_flow",

        "flow_type": "guided",

        "version": 1,

        "display_name": "Appointment Booking Flow",

        "description":
            "Guided appointment booking and doctor consultation flow.",

        "trigger_quick_actions": [
            "Book Appointment",
            "Find Doctor",
        ],

        "trigger_intent_types": [
            "appointment",
            "doctor_search",
            "consultation",
        ],

        "trigger_keywords": [
            "doctor",
            "appointment",
            "hospital",
            "consultation",
            "specialist",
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
                "field_name": "appointment_date",
                "question_key": "hospital_appointment_date",
                "required": True,
            },
        ],

        "total_steps": 3,

        "greeting_message":
            "flow_greeting_hospital",

        "completion_message":
            "flow_complete_hospital",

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

        "priority": 1,

        "is_active": True,

        "is_system_template": True,
    },

    {
        # =====================================================
        # EDUCATION FLOW
        # =====================================================
        "business_category": "education",

        "flow_name": "admission_enquiry_flow",

        "flow_type": "guided",

        "version": 1,

        "display_name": "Admission Enquiry Flow",

        "description":
            "Guided admission and course qualification flow.",

        "trigger_quick_actions": [
            "Admissions",
            "Courses",
            "Fees",
        ],

        "trigger_intent_types": [
            "admission",
            "course_enquiry",
            "education",
        ],

        "trigger_keywords": [
            "course",
            "admission",
            "college",
            "education",
            "fees",
        ],

        "steps": [
            {
                "step_number": 1,
                "field_name": "course",
                "question_key": "education_course",
                "required": True,
                "input_type": "select",
                "dynamic_source": "courses",
            },
            {
                "step_number": 2,
                "field_name":"qualification",
                "question_key": "education_qualification",
                "required": True,
            },
            {
                "step_number": 3,
                "field_name": "intake",
                "question_key": "education_intake",
                "required": True,
                "options": [
                    "2026",
                    "2027",
                    "2028",
                ],
            },
        ],

        "total_steps": 3,

        "greeting_message":
            "flow_greeting_education",

        "completion_message":
            "flow_complete_education",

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

        "priority": 1,

        "is_active": True,

        "is_system_template": True,
    },
]