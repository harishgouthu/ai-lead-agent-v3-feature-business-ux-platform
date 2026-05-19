

def intent_based_fallback(intent: str) -> list[str]:
    normalized_intent = str(intent or "").strip().lower()
    if normalized_intent == "pricing":
        return [
            "What is the price range?",
            "Are there any additional charges?",
            "Can someone explain pricing?",
        ]
    if normalized_intent == "services":
        return [
            "Which service is best for me?",
            "Do you offer customization?",
            "Can I get a consultation?",
        ]
    if normalized_intent == "contact":
        return [
            "Can someone call me?",
            "What are your working hours?",
            "How do I reach your team?",
        ]
    return [
        "What services do you offer?",
        "What are your pricing details?",
        "Can someone contact me?",
    ]



def _build_weak_retrieval_response(intent: str, client_name: str) -> tuple[str, str | None]:
    normalized = str(intent or "").lower()
    if normalized == "pricing":
        return (
            f"I don’t have exact pricing in context yet. Please share your requirement and budget so {client_name} can provide accurate pricing options.",
            None,
        )
    if normalized == "services":
        return (
            "I don’t have enough service context yet. Please share your exact requirement so I can recommend the right service.",
            None,
        )
    if normalized == "contact":
        return (
            "I don’t have contact details in context right now.",
            None,
        )
    return (
        "Could you clarify what you need help with (services, pricing, or contact)?",
        None,
    )




