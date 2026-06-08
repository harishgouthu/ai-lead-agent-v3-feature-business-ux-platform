HOSTEL_ENQUIRY_FLOW = {
    # =====================================================
    # EDUCATION - HOSTEL ENQUIRY FLOW
    # =====================================================

    "business_category": "education",

    "flow_name": "hostel_enquiry_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Hostel Enquiry Flow",

    "description":
        "Guided hostel accommodation and student housing enquiry flow.",

    "trigger_quick_actions": [
        "Hostel",
    ],

    "trigger_intent_types": [
        "hostel_enquiry",
        "accommodation",
        "student_housing",
        "hostel_facility",
    ],

    "trigger_keywords": [
        "hostel",
        "accommodation",
        "room",
        "stay",
        "boarding",
        "student housing",
        "boys hostel",
        "girls hostel",
        "mess",
        "food",
        "residential",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "course_interest",
            "question_key": "hostel_course_interest",
            "required": True,
            "input_type": "select",
            "dynamic_source": "courses",
        },
        {
            "step_number": 2,
            "field_name": "hostel_required",
            "question_key": "hostel_required",
            "required": True,
            "options": [
                "Yes",
                "No",
            ],
        },
        {
            "step_number": 3,
            "field_name": "hostel_type",
            "question_key": "hostel_type",
            "required": False,
            "options": [
                "Boys Hostel",
                "Girls Hostel",
                "Either",
            ],
        },
        {
            "step_number": 4,
            "field_name": "room_preference",
            "question_key": "hostel_room_preference",
            "required": False,
            "options": [
                "Single Sharing",
                "Double Sharing",
                "Triple Sharing",
                "Any Available",
            ],
        },
        {
            "step_number": 5,
            "field_name": "hostel_information_required",
            "question_key": "hostel_information_required",
            "required": True,
            "options": [
                "Hostel Fee",
                "Room Availability",
                "Food Facility",
                "Rules & Regulations",
                "Complete Hostel Details",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_hostel_enquiry",

    "completion_message":
        "flow_complete_hostel_enquiry",

    "fallback_message":
        "fallback_general",

    "auto_trigger_lead_capture": True,

    "required_lead_fields": [
        "name",
        "phone",
        "email",
    ],

    "supported_languages": [
        "en", "te", "hi",
        "ta", "kn", "ml",
        "bn", "mr", "gu", "pa",
    ],

    "priority": 6,

    "is_recommended": False,

    "is_active": True,

    "is_system_template": True,
}