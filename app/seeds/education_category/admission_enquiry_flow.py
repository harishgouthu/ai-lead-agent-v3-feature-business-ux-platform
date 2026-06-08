ADMISSION_ENQUIRY_FLOW = {
    # =====================================================
    # EDUCATION - ADMISSION ENQUIRY FLOW
    # =====================================================

    "business_category": "education",

    "flow_name": "admission_enquiry_flow",

    "flow_type": "guided",

    "version": 2,

    "display_name": "Admission Enquiry Flow",

    "description":
        "Guided admission qualification and student onboarding flow.",

    "trigger_quick_actions": [
        "Admissions",
    ],

    "trigger_intent_types": [
        "admission",
        "admission_enquiry",
        "apply_admission",
        "student_admission",
    ],

    "trigger_keywords": [
        "admission",
        "apply",
        "join",
        "college admission",
        "course admission",
        "seat",
        "enrollment",
        "application",
        "admission process",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "course_interest",
            "question_key": "admission_course_interest",
            "required": True,
            "input_type": "select",
            "dynamic_source": "courses",
        },
        {
            "step_number": 2,
            "field_name": "highest_qualification",
            "question_key": "admission_highest_qualification",
            "required": True,
            "options": [
                "10th",
                "Intermediate",
                "Diploma",
                "Degree",
                "Post Graduation",
            ],
        },
        {
            "step_number": 3,
            "field_name": "academic_year",
            "question_key": "admission_academic_year",
            "required": True,
            "options": [
                "Current Academic Year",
                "Next Academic Year",
            ],
        },
        {
            "step_number": 4,
            "field_name": "admission_mode",
            "question_key": "admission_mode",
            "required": False,
            "options": [
                "Online Admission",
                "Campus Admission",
                "Need Guidance",
            ],
        },
        {
            "step_number": 5,
            "field_name": "counselling_required",
            "question_key": "admission_counselling_required",
            "required": False,
            "options": [
                "Yes",
                "No",
            ],
        },
    ],

    "total_steps": 5,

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
        "email",
    ],

    "supported_languages": [
        "en", "te", "hi",
        "ta", "kn", "ml",
        "bn", "mr", "gu", "pa",
    ],

    "priority": 1,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}