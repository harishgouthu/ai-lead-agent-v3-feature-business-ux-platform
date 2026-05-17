from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class LeadFSMContext:
    lead_data: dict[str, Any] = field(default_factory=dict)
    next_field: str | None = None
    retry_count: int = 0
    validation_error: str | None = None
    paused: bool = False
    awaiting_confirmation: bool = False
    interruption_state: dict[str, Any] = field(default_factory=dict)
    consent_state: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "LeadFSMContext":
        raw = data if isinstance(data, dict) else {}
        return cls(
            lead_data=dict(raw.get("lead_data") or {}),
            next_field=raw.get("next_field"),
            retry_count=int(raw.get("retry_count", 0) or 0),
            validation_error=raw.get("validation_error"),
            paused=bool(raw.get("paused", False)),
            awaiting_confirmation=bool(raw.get("awaiting_confirmation", False)),
            interruption_state=dict(raw.get("interruption_state") or {}),
            consent_state=dict(raw.get("consent_state") or {}),
            metadata={k: v for k, v in raw.items() if k not in {
                "lead_data", "next_field", "retry_count", "validation_error",
                "paused", "awaiting_confirmation", "interruption_state", "consent_state",
            }},
        )

    def to_dict(self) -> dict[str, Any]:
        payload = dict(self.metadata)
        payload.update({
            "lead_data": dict(self.lead_data),
            "next_field": self.next_field,
            "retry_count": self.retry_count,
            "validation_error": self.validation_error,
            "paused": self.paused,
            "awaiting_confirmation": self.awaiting_confirmation,
            "interruption_state": dict(self.interruption_state),
            "consent_state": dict(self.consent_state),
        })
        return payload

    def reset(self, first_required_field: str | None = None) -> None:
        self.lead_data = {}
        self.next_field = first_required_field
        self.retry_count = 0
        self.validation_error = None

    def reset_retries(self) -> None:
        self.retry_count = 0

    def clear_validation(self) -> None:
        self.validation_error = None
