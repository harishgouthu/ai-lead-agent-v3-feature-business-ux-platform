


def empty_result_response(intent: str, client_name: str) -> str:
    normalized_intent = str(intent or "").strip().lower()
    if normalized_intent == "pricing":
        return f"I don’t have exact pricing in context yet. Please share your requirement and {client_name} can provide accurate pricing details."
    if normalized_intent == "services":
        return f"I don’t have enough service details in context. I can arrange a quick consultation with {client_name} to recommend the right service."
    if normalized_intent == "contact":
        return "I don’t have contact details in context right now. Please try again later or ask for specific details like phone or email."
    return (
        f"I couldn’t find exact company information in my current knowledge base. "
        f"You can ask about services, pricing, documents, or contact details."
    )
