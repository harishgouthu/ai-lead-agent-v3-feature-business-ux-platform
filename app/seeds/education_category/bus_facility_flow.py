BUS_FACILITY_FLOW = {
    # =====================================================
    # EDUCATION - BUS FACILITY FLOW
    # =====================================================

    "business_category": "education",

    "flow_name": "bus_facility_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Bus Facility Flow",

    "description":
        "Guided transport and bus facility enquiry flow.",

    "trigger_quick_actions": [
        "Bus Facility",
    ],

    "trigger_intent_types": [
        "transport_enquiry",
        "bus_facility",
        "college_transport",
        "bus_route",
    ],

    "trigger_keywords": [
        "bus",
        "transport",
        "route",
        "pickup",
        "drop",
        "college bus",
        "transport facility",
        "travel",
        "bus fee",
        "bus route",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "course_interest",
            "question_key": "bus_course_interest",
            "required": True,
            "input_type": "select",
            "dynamic_source": "courses",
        },
        {
            "step_number": 2,
            "field_name": "student_location",
            "question_key": "bus_student_location",
            "required": True,
        },
        {
            "step_number": 3,
            "field_name": "transport_requirement",
            "question_key": "bus_transport_requirement",
            "required": True,
            "options": [
                "Pickup Only",
                "Drop Only",
                "Pickup And Drop",
            ],
        },
        {
            "step_number": 4,
            "field_name": "information_required",
            "question_key": "bus_information_required",
            "required": True,
            "options": [
                "Route Availability",
                "Pickup Point",
                "Transport Fee",
                "Complete Transport Details",
            ],
        },
        {
            "step_number": 5,
            "field_name": "admission_status",
            "question_key": "bus_admission_status",
            "required": False,
            "options": [
                "Already Admitted",
                "Planning Admission",
                "Just Enquiring",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_bus_facility",

    "completion_message":
        "flow_complete_bus_facility",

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

    "priority": 7,

    "is_recommended": False,

    "is_active": True,

    "is_system_template": True,
}