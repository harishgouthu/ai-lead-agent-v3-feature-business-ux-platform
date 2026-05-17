from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class PromptContext:
    client_name: str
    message: str
    history: list[str]
    retrieved_chunks: list[Any]
    intent: str
    intent_hint: str
    fsm_state: str | None = None
    requirement_context: str | None = None
    context_data: dict[str, Any] = field(default_factory=dict)
