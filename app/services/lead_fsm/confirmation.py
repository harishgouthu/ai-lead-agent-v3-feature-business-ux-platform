from __future__ import annotations

from app.services.lead_fsm.policies import NO_CONFIRMATIONS, YES_CONFIRMATIONS


class LeadConfirmationEngine:
    def parse_confirmation(self, message: str) -> str:
        return str(message or "").strip().lower()

    def build_confirmation_state(self, parsed: str) -> dict[str, bool]:
        return {
            "is_yes": parsed in YES_CONFIRMATIONS,
            "is_no": parsed in NO_CONFIRMATIONS,
            "is_unclear": parsed not in YES_CONFIRMATIONS and parsed not in NO_CONFIRMATIONS,
        }

    def determine_confirmation_result(self, message: str) -> str:
        state = self.build_confirmation_state(self.parse_confirmation(message))
        if state["is_yes"]:
            return "confirmed"
        if state["is_no"]:
            return "declined"
        return "unclear"
