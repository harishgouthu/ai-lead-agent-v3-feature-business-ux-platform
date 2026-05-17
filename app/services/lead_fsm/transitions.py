from __future__ import annotations

from app.services.lead_fsm.models import FSMTransitionResult


class LeadTransitionEngine:
    def should_advance(self, lead_data: dict, required_fields: list[str]) -> bool:
        return all(str(lead_data.get(f, "")).strip() for f in required_fields)

    def should_retry(self, validation_ok: bool) -> bool:
        return not validation_ok

    def should_reset(self, retry_count: int, limit: int = 3) -> bool:
        return retry_count > limit

    def should_complete(self, state: str, confirmed: bool) -> bool:
        return state == "confirming" and confirmed

    def next_state(self, current_state: str, event: str) -> FSMTransitionResult:
        mapping = {
            ("idle", "start"): "collecting",
            ("collecting", "all_fields_collected"): "confirming",
            ("confirming", "lead_confirmed"): "captured",
            ("confirming", "lead_declined"): "collecting",
        }
        nxt = mapping.get((current_state, event))
        return FSMTransitionResult(should_transition=bool(nxt), next_state=nxt, event_type=event if nxt else None)
