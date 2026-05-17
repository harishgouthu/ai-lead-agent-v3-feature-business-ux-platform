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
}

YES_CONFIRMATIONS = {
    "yes", "y", "confirm", "ok", "okay", "sure",
    "avunu", "sare", "ok andi",
    "haan", "ha", "theek hai",
    "aama", "seri",
    "howdu", "sari",
}
NO_CONFIRMATIONS = {"no", "n", "edit", "change", "kaadu", "vaddu", "nahi", "illa", "beda"}

RETRY_LIMIT = 3
SHORT_MESSAGE_GUARD_WORDS = 2
