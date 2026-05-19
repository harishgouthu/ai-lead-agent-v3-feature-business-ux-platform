from typing import Any

from app.db.models import LeadFSMState


def _build_fsm_assistant_response(client_name: str, fsm_state: LeadFSMState, context_data: dict[str, Any]) -> str | None:
    retry_count = int(context_data.get("retry_count", 0) or 0)
    validation_error = str(context_data.get("validation_error") or "")
    if fsm_state == LeadFSMState.collecting:
        lead_data = dict(context_data.get("lead_data") or {})
        has_name = bool(str(lead_data.get("name", "")).strip())
        has_phone = bool(str(lead_data.get("phone", "")).strip())

        if has_name and not has_phone:
            return f"Thanks {lead_data['name']}, please share your phone number so {client_name} can contact you."
        if has_phone and not has_name:
            return "Thanks! Could you share your name so I can complete your request?"

        next_field = str(context_data.get("next_field") or "name").lower()
        if next_field == "phone":
            if validation_error == "invalid_phone" and retry_count >= 2:
                return "Please send a valid phone number with country code if applicable (digits only)."
            return "Could you share your phone number?"
        if next_field == "name":
            if validation_error == "invalid_name" and retry_count >= 2:
                return "Please share only your name (letters only)."
            return "Could you share your name and phone number?"

    if fsm_state == LeadFSMState.confirming:
        lead_data = dict(context_data.get("lead_data") or {})
        summary_bits = []
        if lead_data.get("name"):
            summary_bits.append(f"Name: {lead_data['name']}")
        if lead_data.get("phone"):
            summary_bits.append(f"Phone: {lead_data['phone']}")
        details = "\n".join(f"- {bit}" for bit in summary_bits) or "- Name and phone captured"
        suffix = "\nReply YES to confirm or NO to update."
        if validation_error == "confirm_unclear" and retry_count >= 2:
            suffix = "\nPlease reply only YES or NO."
        return f"Please confirm these details:\n{details}{suffix}"

    return None