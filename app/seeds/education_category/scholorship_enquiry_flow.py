SCHOLORSHIP_ENQUIRY_FLOW = {
    # =====================================================
    # EDUCATION - SCHOLARSHIP ENQUIRY FLOW
    # =====================================================

    "business_category": "education",

    "flow_name": "scholarship_enquiry_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Scholarship Enquiry Flow",

    "description":
        "Guided scholarship eligibility and financial assistance enquiry flow.",

    "trigger_quick_actions": [
        "Scholarships",
    ],

    "trigger_intent_types": [
        "scholarship_enquiry",
        "financial_aid",
        "fee_concession",
        "scholarship_eligibility",
    ],

    "trigger_keywords": [
        "scholarship",
        "financial aid",
        "fee concession",
        "discount",
        "government scholarship",
        "merit scholarship",
        "minority scholarship",
        "reimbursement",
        "financial support",
        "education loan",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "course_interest",
            "question_key": "scholarship_course_interest",
            "required": True,
            "input_type": "select",
            "dynamic_source": "courses",
        },
        {
            "step_number": 2,
            "field_name": "academic_performance",
            "question_key": "scholarship_academic_performance",
            "required": True,
            "options": [
                "Above 90%",
                "75% - 90%",
                "60% - 75%",
                "Below 60%",
            ],
        },
        {
            "step_number": 3,
            "field_name": "scholarship_category",
            "question_key": "scholarship_category",
            "required": False,
            "options": [
                "Merit Scholarship",
                "Need Based Scholarship",
                "Government Scholarship",
                "Sports Quota",
                "Not Sure",
            ],
        },
        {
            "step_number": 4,
            "field_name": "education_level",
            "question_key": "scholarship_education_level",
            "required": True,
            "options": [
                "Intermediate",
                "Diploma",
                "Degree",
                "Post Graduation",
            ],
        },
        {
            "step_number": 5,
            "field_name": "loan_assistance_required",
            "question_key": "scholarship_loan_assistance",
            "required": False,
            "options": [
                "Yes",
                "No",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_scholarship_enquiry",

    "completion_message":
        "flow_complete_scholarship_enquiry",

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

    "priority": 4,

    "is_recommended": True,

    "is_active": True,

    "is_system_template": True,
}