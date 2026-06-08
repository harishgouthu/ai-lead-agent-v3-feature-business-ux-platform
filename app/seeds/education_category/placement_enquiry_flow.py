PLACEMENT_ENQUIRY_FLOW = {
    # =====================================================
    # EDUCATION - PLACEMENT ENQUIRY FLOW
    # =====================================================

    "business_category": "education",

    "flow_name": "placement_enquiry_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Placement Enquiry Flow",

    "description":
        "Guided placement assistance and career opportunity enquiry flow.",

    "trigger_quick_actions": [
        "Placements",
    ],

    "trigger_intent_types": [
        "placement_enquiry",
        "career_support",
        "job_assistance",
        "campus_placement",
    ],

    "trigger_keywords": [
        "placement",
        "placements",
        "job",
        "jobs",
        "career",
        "campus placement",
        "internship",
        "package",
        "salary",
        "recruitment",
        "companies",
        "employment",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "course_interest",
            "question_key": "placement_course_interest",
            "required": True,
            "input_type": "select",
            "dynamic_source": "courses",
        },
        {
            "step_number": 2,
            "field_name": "career_goal",
            "question_key": "placement_career_goal",
            "required": True,
            "options": [
                "Software Jobs",
                "Core Industry Jobs",
                "Government Jobs",
                "Higher Studies",
                "Business / Startup",
            ],
        },
        {
            "step_number": 3,
            "field_name": "placement_information_required",
            "question_key": "placement_information_required",
            "required": True,
            "options": [
                "Placement Statistics",
                "Recruiting Companies",
                "Internships",
                "Highest Package",
                "Average Package",
                "Complete Placement Details",
            ],
        },
        {
            "step_number": 4,
            "field_name": "graduation_timeline",
            "question_key": "placement_graduation_timeline",
            "required": False,
            "options": [
                "Currently Studying",
                "Within 1 Year",
                "Within 2 Years",
                "Already Graduated",
            ],
        },
        {
            "step_number": 5,
            "field_name": "placement_guidance_required",
            "question_key": "placement_guidance_required",
            "required": False,
            "options": [
                "Yes",
                "No",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_placement_enquiry",

    "completion_message":
        "flow_complete_placement_enquiry",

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

    "priority": 5,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}