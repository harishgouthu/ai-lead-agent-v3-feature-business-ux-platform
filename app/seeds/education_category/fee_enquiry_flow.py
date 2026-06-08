FEE_ENQUIRY_FLOW = {
    # =====================================================
    # EDUCATION - FEE ENQUIRY FLOW
    # =====================================================

    "business_category": "education",

    "flow_name": "fee_enquiry_flow",

    "flow_type": "guided",

    "version": 1,

    "display_name": "Fee Enquiry Flow",

    "description":
        "Guided fee structure and payment assistance enquiry flow.",

    "trigger_quick_actions": [
        "Fee Structure",
    ],

    "trigger_intent_types": [
        "fee_enquiry",
        "course_fee",
        "tuition_fee",
        "payment_enquiry",
    ],

    "trigger_keywords": [
        "fee",
        "fees",
        "fee structure",
        "tuition fee",
        "course fee",
        "payment",
        "semester fee",
        "hostel fee",
        "bus fee",
        "installment",
    ],

    "steps": [
        {
            "step_number": 1,
            "field_name": "course_interest",
            "question_key": "fee_course_interest",
            "required": True,
            "input_type": "select",
            "dynamic_source": "courses",
        },
        {
            "step_number": 2,
            "field_name": "admission_year",
            "question_key": "fee_admission_year",
            "required": True,
            "options": [
                "Current Academic Year",
                "Next Academic Year",
            ],
        },
        {
            "step_number": 3,
            "field_name": "fee_information_required",
            "question_key": "fee_information_required",
            "required": True,
            "options": [
                "Course Fee",
                "Hostel Fee",
                "Transport Fee",
                "Complete Fee Structure",
            ],
        },
        {
            "step_number": 4,
            "field_name": "payment_preference",
            "question_key": "fee_payment_preference",
            "required": False,
            "options": [
                "One Time",
                "Semester Wise",
                "Installments",
                "Need Guidance",
            ],
        },
        {
            "step_number": 5,
            "field_name": "scholarship_interest",
            "question_key": "fee_scholarship_interest",
            "required": False,
            "options": [
                "Yes",
                "No",
            ],
        },
    ],

    "total_steps": 5,

    "greeting_message":
        "flow_greeting_fee_enquiry",

    "completion_message":
        "flow_complete_fee_enquiry",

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