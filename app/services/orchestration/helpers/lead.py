from dataclasses import dataclass
from typing import Any

from app.db.models import Client, Lead


def is_lead_complete(lead_data: dict[str, Any], required_fields: list[str]) -> bool:
    return all(str(lead_data.get(f, "")).strip() for f in required_fields)

def get_required_fields(client: Client) -> list[str]:
    """
    FINAL PRODUCTION VERSION

    ✔ Only contact fields handled by FSM
    ✔ Removes qualification fields (handled earlier)
    ✔ Prevents bad conversation flow
    ✔ Supports client customization safely
    """

    fields = getattr(client, "required_lead_fields", None)

    # 🔥 Default safe fields (ONLY contact)
    default_fields = ["name", "phone"]

    if not fields:
        return default_fields

    # 🔥 Normalize + clean
    cleaned = [
        str(f).strip().lower()
        for f in fields
        if f and str(f).strip()
    ]

    # 🔥 Remove qualification fields (handled before FSM)
    EXCLUDED_FIELDS = {
        "budget",
        "location",
        "timeline",
        "requirement",
        "intent",
        "query",
    }

    filtered = [f for f in cleaned if f not in EXCLUDED_FIELDS]

    # 🔥 Ensure minimum required fields exist
    if "name" not in filtered:
        filtered.insert(0, "name")

    if "phone" not in filtered:
        filtered.append("phone")

    return filtered


@dataclass(slots=True)
class LeadCaptureResult:
    lead_id: int | None
    is_repeat: bool | None
    lead_row: Lead | None