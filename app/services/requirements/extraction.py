import re
from typing import Any

from app.services.policies.lead_policy import looks_like_requirement_or_buying_signal


def extract_structured_requirement(raw_message: str) -> dict[str, Any]:
    text = str(raw_message or "").strip()
    low = text.lower()
    budget = re.search(r"(?:budget|under|within|between)\s*[:\-]?\s*([\d,]+(?:\.\d+)?(?:\s*(?:k|lakh|lac|cr|crore|m))?)", low)
    timeline = re.search(r"(?:in|within|by)\s+(\d+\s*(?:days?|weeks?|months?))", low)
    location = re.search(r"(?:in|at|near)\s+([a-zA-Z ]{2,40})", text)
    ptype = re.search(r"\b(apartment|flat|villa|plot|office|shop|house|2bhk|3bhk|4bhk)\b", low)
    urgency = "high" if any(k in low for k in ["urgent", "asap", "immediately"]) else "normal"
    strength = "high" if looks_like_requirement_or_buying_signal(text) else "low"
    return {
        "raw": text,
        "location": location.group(1).strip() if location else None,
        "budget": budget.group(1).strip() if budget else None,
        "property_type": ptype.group(1) if ptype else None,
        "timeline": timeline.group(1).strip() if timeline else None,
        "urgency": urgency,
        "intent_strength": strength,
    }