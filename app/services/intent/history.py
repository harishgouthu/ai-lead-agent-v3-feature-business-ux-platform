from typing import Any


def update_intent_history(context_data: dict[str, Any], intent: str, limit: int = 5) -> list[str]:
    intent = str(intent or "general")
    history = [
        str(i or "general")
        for i in list(context_data.get("intent_history") or [])[-limit:]
    ]
    if history and history[-1] == intent:
        context_data["intent_history"] = history
        return history
    history.append(intent)
    history = [str(i or "general") for i in history[-limit:]]
    context_data["intent_history"] = history
    return history
