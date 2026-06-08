COUNSELOR_CONNECT_FLOW = {
    # =====================================================
    # EDUCATION - COUNSELOR CONNECT FLOW
    # =====================================================

    "business_category": "education",

    "flow_name": "counselor_connect_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Counselor Connect Flow",

    "description":
        "Guided student counselling and admission guidance flow.",

    "trigger_quick_actions": [
        "Talk To Counselor",
    ],

    "trigger_intent_types": [
        "counselor_connect",
        "student_counselling",
        "career_guidance",
        "admission_guidance",
    ],

    "trigger_keywords": [
        "counselor",
        "counselling",
        "career guidance",
        "guidance",
        "help",
        "admission help",
        "which course",
        "career",
        "advisor",
        "consultation",
        "education guidance",
        "student support",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "education_level",
            "question_key": "counselor_education_level",
            "required": True,
            "options": [
                "10th Completed",
                "Intermediate",
                "Diploma",
                "Degree",
                "Graduate",
                "Post Graduate",
            ],
        },
        {
            "step_number": 2,
            "field_name": "guidance_required",
            "question_key": "counselor_guidance_required",
            "required": True,
            "options": [
                "Course Selection",
                "Admission Process",
                "Fee Information",
                "Scholarships",
                "Placements",
                "Career Guidance",
                "Complete Counselling",
            ],
        },
        {
            "step_number": 3,
            "field_name": "preferred_course_area",
            "question_key": "counselor_course_area",
            "required": False,
            "options": [
                "Engineering",
                "Management",
                "Computer Science",
                "Healthcare",
                "Arts & Science",
                "Commerce",
                "Not Sure",
            ],
        },
        {
            "step_number": 4,
            "field_name": "preferred_contact_mode",
            "question_key": "counselor_contact_mode",
            "required": True,
            "options": [
                "Phone Call",
                "WhatsApp",
                "Video Call",
                "Campus Visit",
            ],
        },
        {
            "step_number": 5,
            "field_name": "preferred_contact_time",
            "question_key": "counselor_contact_time",
            "required": False,
            "options": [
                "Morning",
                "Afternoon",
                "Evening",
                "Any Time",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_counselor_connect",

    "completion_message":
        "flow_complete_counselor_connect",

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

    "priority": 8,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}