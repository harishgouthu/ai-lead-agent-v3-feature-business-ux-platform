PROPERTY_SEARCH_FLOW = {
    # =====================================================
    # REAL ESTATE FLOW
    # =====================================================

    "business_category": "real_estate",

    "flow_name": "property_search_flow",

    "flow_type": "guided",

    "version": 2,

    "display_name": "Property Search Flow",

    "description": (
        "Guided property search and site visit qualification flow."
    ),

    "trigger_quick_actions": [
    "Available Properties",
    "Price Details",
    "Book Site Visit", ],

    "trigger_intent_types": [
        "property_search",
        "property_enquiry",
        "site_visit",
        "price_enquiry",
    ],

    "trigger_keywords": [
        "buy",
        "sell",
        "rent",
        "property",
        "apartment",
        "villa",
        "plot",
        "commercial",
        "flat",
        "2bhk",
        "3bhk",
        "price",
        "loan",
        "brochure",
        "location",
        "investment",
        "site visit",
        "real estate",
    ],

    "steps": [
        {
            "step_number": 1,

            "step_type": "question",

            "field_name": "property_type",

            "question_key": "real_estate_property_type",

            "question_text": "What type of property are you looking for?",

            "question_translations": {
                "en": "What type of property are you looking for?",
                "te": "మీరు ఏ రకమైన ప్రాపర్టీ కోసం చూస్తున్నారు?",
                "hi": "आप किस प्रकार की प्रॉपर्टी की तलाश कर रहे हैं?"
            },

            "required": True,

            "options": [
                {
                    "value": "Apartment",
                    "translations": {
                        "en": "Apartment",
                        "te": "అపార్ట్మెంట్",
                        "hi": "अपार्टमेंट"
                    },
                },
                {
                    "value": "Villa",
                    "translations": {
                        "en": "Villa",
                        "te": "విల్లా",
                        "hi": "विला"
                    },
                },
                {
                    "value": "Plot",
                    "translations": {
                        "en": "Plot",
                        "te": "ప్లాట్",
                        "hi": "प्लॉट"
                    },
                },
                {
                    "value": "Commercial",
                    "translations": {
                        "en": "Commercial",
                        "te": "కమర్షియల్",
                        "hi": "वाणिज्यिक"
                    },
                },
            ],
        },

        {
            "step_number": 2,

            "step_type": "question",

            "field_name": "budget",

            "question_key": "real_estate_budget",

            "question_text": None,

            "question_translations": {},

            "required": True,
        },

        {
            "step_number": 3,

            "step_type": "question",

            "field_name": "location",

            "question_key": "real_estate_location",

            "question_text": None,

            "question_translations": {},

            "required": True,
        },

        {
            "step_number": 4,

            "step_type": "question",

            "field_name": "purpose",

            "question_key": None,

            "question_text": "What is your purpose for this property?",

            "question_translations": {
                "en": "What is your purpose for this property?",
                "te": "ఈ ప్రాపర్టీ కోసం మీ ఉద్దేశ్యం ఏమిటి?",
                "hi": "इस प्रॉपर्टी के लिए आपका उद्देश्य क्या है?"
            },

            "required": True,

            "options": [
                {
                    "value": "Buy",
                    "translations": {
                        "en": "Buy",
                        "te": "కొనుగోలు",
                        "hi": "खरीदें"
                    },
                },
                {
                    "value": "Rent",
                    "translations": {
                        "en": "Rent",
                        "te": "అద్దె",
                        "hi": "किराये पर"
                    },
                },
                {
                    "value": "Investment",
                    "translations": {
                        "en": "Investment",
                        "te": "పెట్టుబడి",
                        "hi": "निवेश"
                    },
                },
            ],
        },

        {
            "step_number": 5,

            "step_type": "retrieval",

            "field_name": "matching_properties",

            "retrieval_result_key":
                "matching_properties",

            "retrieval_config": {
                "query_template":
                    "{property_type} {budget} {location} {purpose}",

                "intent":
                    "general",

                "top_k": 5,
            },

            "message_key":
                "properties_found",

            "fallback_key":
                "no_properties_found",
        },

        {
            "step_number": 6,

            "step_type": "question",

            "field_name": "site_visit_required",

            "question_key": None,

            "question_text": "Would you like to schedule a site visit?",

            "question_translations": {
                "en": "Would you like to schedule a site visit?",
                "te": "మీరు సైట్ విజిట్ షెడ్యూల్ చేయాలనుకుంటున్నారా?",
                "hi": "क्या आप साइट विजिट शेड्यूल करना चाहेंगे?"
            },

            "required": False,

            "options": [
                {
                    "value": "Yes",
                    "translations": {
                        "en": "Yes",
                        "te": "అవును",
                        "hi": "हाँ"
                    }
                },
                {
                    "value": "No",
                    "translations": {
                        "en": "No",
                        "te": "కాదు",
                        "hi": "नहीं"
                    }
                }
            ]
        }
    ],

    "total_steps": 6,

    "greeting_message": "flow_greeting_real_estate",

    "completion_message": "flow_complete_real_estate",

    "fallback_message": "fallback_real_estate",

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