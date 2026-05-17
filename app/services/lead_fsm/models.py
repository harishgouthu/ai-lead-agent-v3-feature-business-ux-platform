from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class LeadExtractionResult:
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    location: str | None = None
    budget: str | None = None
    requirements: str | None = None
    entities: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ValidationResult:
    is_valid: bool
    error_code: str | None = None
    normalized_value: str | None = None


@dataclass(slots=True)
class FSMTransitionResult:
    should_transition: bool
    next_state: str | None = None
    event_type: str | None = None


@dataclass(slots=True)
class RetryDecision:
    retry_count: int
    should_abort: bool
    retry_limit_reached: bool
