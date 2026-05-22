from __future__ import annotations

GREETING_MESSAGES = {
    "hi",
    "hello",
    "hey",
    "good morning",
    "good evening",
    "/start",
}

QUESTION_INTENTS = {"general", "pricing", "services", "contact", "product_inquiry"}
LEAD_START_INTENTS = {"lead_capture", "contact", "pricing", "product_inquiry"}
INFORMATIONAL_INTENTS = {"general", "documents"}

EXPLICIT_LEAD_PHRASES = {
    "call me", "contact me", "reach me", "callback", "call back",
    "need demo", "want demo", "book demo", "schedule demo",
    "need consultation", "consultation required",
    "talk to sales", "speak with sales", "connect to sales",
    "speak with advisor", "talk to advisor",
    "book appointment", "schedule meeting",
    "interested in buying", "i want to buy",
    "demo kavali", "callback kavali", "call cheyyandi", "sales tho matladali",
    "consultation kavali", "meeting arrange cheyyandi",
    "mujhe call karo", "demo chahiye", "consultation chahiye", "sales se baat karni hai",
    "demo venum", "call pannunga", "sales pesanum",
    "demo beku", "call madi", "sales jothe mathadbeku",
    "కాల్ చెయ్యండి", "మాకు కాల్ చేయండి", "డెమో కావాలి",
    "मुझे कॉल करो", "कॉल कीजिए", "डेमो चाहिए",
    "கால் பண்ணுங்கள்", "டெமோ வேண்டும்",
    "ನನಗೆ ಕರೆ ಮಾಡಿ", "ಡೆಮೋ ಬೇಕು",
    "വിളിക്കൂ", "ഡെമോ വേണം",
    "मला कॉल करा", "डेमो पाहिजे",
}

YES_CONFIRMATIONS = {
    "yes", "y", "confirm", "ok", "okay", "sure", "continue",
    "avunu", "sare", "ok andi", "అవును", "సరే",
    "haan", "ha", "theek hai", "हाँ", "ठीक है",
    "aama", "seri", "ஆம்", "சரி",
    "howdu", "sari", "ಹೌದು", "ಸರಿ",
    "athe", "ശരി", "അതെ",
    "হ্যাঁ", "ঠিক আছে",
    "हो", "ठीक",
    "હા", "બરાબર",
    "ਹਾਂ", "ਠੀਕ ਹੈ",
}
NO_CONFIRMATIONS = {
    "no", "n", "edit", "change", "cancel",
    "kaadu", "vaddu", "ಕాదు", "కాదు", "వద్దు",
    "nahi", "नहीं",
    "illa", "இல்லை",
    "beda", "ಬೇಡ",
    "alla", "അല്ല",
    "না", "না চাই",
    "नको",
    "ના",
    "ਨਹੀਂ",
}

RETRY_LIMIT = 3
SHORT_MESSAGE_GUARD_WORDS = 2


INVALID_BARE_NAME_VALUES = {

    # lead trigger phrases
    "call me",
    "contact me",
    "reach me",
    "callback",
    "call back",

    # greetings
    "hi",
    "hello",
    "hey",
    "good morning",
    "good evening",

    # conversational fillers
    "okay",
    "ok",
    "sure",
    "yes",
    "no",
    "hmm",
    "hmmm",
    "continue",
    "tell me",
    "go on",
    "fine",
    "alright",
    "thanks",
    "thank you",

    # generic invalid identity phrases
    "myself",
    "its me",
    "it's me",
    "name",
    "unknown",

    # business informational terms
    "pricing",
    "services",
    "details",
    "information",
    "demo",

    # negative intent
    "not interested",
    "cancel",
    "stop",
}