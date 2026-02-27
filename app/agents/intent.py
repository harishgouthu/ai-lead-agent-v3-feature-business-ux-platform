from app.agents.prompts import INTENT_PROMPT


async def classify_intent(message: str) -> str:
    text = message.lower()
    if any(token in text for token in ['price', 'course', 'details', 'information']):
        return 'INFO'
    if any(token in text for token in ['call me', 'contact me', 'name is', 'phone']):
        return 'LEAD'
    if any(token in text for token in ['problem', 'issue', 'support', 'help']):
        return 'SUPPORT'
    if any(token in text for token in ['hi', 'hello', 'hey']):
        return 'CHITCHAT'
    _ = INTENT_PROMPT
    return 'FALLBACK'
