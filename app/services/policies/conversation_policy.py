from typing import Any

from app.db.models import LeadFSMState


def resolve_conversation_stage(
    *,
    intent: str,
    context_data: dict[str, Any],
    lead_score: int,
    lead_fsm_state: LeadFSMState,
    frustration: bool,
) -> str:
    if frustration:
        return "support"
    if lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
        return "lead_capture"
    if lead_fsm_state == LeadFSMState.captured:
        return "post_conversion"
    if context_data.get("awaiting_soft_cta_consent"):
        return "consent"
    if context_data.get("soft_cta_active"):
        return "soft_cta"
    if intent == "support":
        return "support"
    if intent in {"general", "documents", "contact"}:
        return "discovery"
    if intent == "services":
        return "exploration"
    if intent in {"pricing", "product_inquiry"}:
        return "buying_intent" if lead_score >= 65 else "evaluation"
    if intent == "lead_capture":
        return "consent"
    return "discovery"