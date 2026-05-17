from __future__ import annotations

from typing import Any


class LeadRecoveryEngine:
    def recover_invalid_state(self, context_data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(context_data.get("lead_data"), dict):
            context_data["lead_data"] = {}
        return context_data

    def repair_context(self, context_data: dict[str, Any]) -> dict[str, Any]:
        context_data.setdefault("lead_data", {})
        context_data.setdefault("retry_count", 0)
        return context_data

    def resume_previous_state(self, context_data: dict[str, Any], default_state: str = "idle") -> str:
        return str(context_data.get("fsm_paused_state") or default_state)

    def recover_partial_lead(self, context_data: dict[str, Any]) -> dict[str, Any]:
        lead_data = context_data.get("lead_data") or {}
        context_data["lead_data"] = {k: v for k, v in lead_data.items() if v}
        return context_data
