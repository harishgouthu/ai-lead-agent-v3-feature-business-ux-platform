COURSE_SELECTION_FLOW = {
    # =====================================================
    # EDUCATION - COURSE SELECTION FLOW
    # =====================================================

    "business_category": "education",

    "flow_name": "course_selection_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Course Selection Flow",

    "description":
        "Guided course discovery and eligibility qualification flow.",

    "trigger_quick_actions": [
        "Courses",
    ],

    "trigger_intent_types": [
        "course_search",
        "course_selection",
        "course_enquiry",
    ],

    "trigger_keywords": [
        "course",
        "courses",
        "btech",
        "mba",
        "mca",
        "degree",
        "diploma",
        "training",
        "program",
        "education",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "education_level",
            "question_key": "education_level",
            "required": True,
            "options": [
                "Intermediate",
                "Diploma",
                "Degree",
                "Post Graduation",
            ],
        },
        {
            "step_number": 2,
            "field_name": "course_interest",
            "question_key": "course_interest",
            "required": True,
            "input_type": "select",
            "dynamic_source": "courses",
        },
        {
            "step_number": 3,
            "field_name": "career_goal",
            "question_key": "career_goal",
            "required": False,
            "options": [
                "Job",
                "Higher Studies",
                "Government Jobs",
                "Business",
            ],
        },
        {
            "step_number": 4,
            "field_name": "preferred_mode",
            "question_key": "preferred_mode",
            "required": False,
            "options": [
                "Regular",
                "Online",
                "Weekend",
            ],
        },
    ],

    "total_steps": 4,

    "greeting_message":
        "flow_greeting_course_selection",

    "completion_message":
        "flow_complete_course_selection",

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

    "priority": 2,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}