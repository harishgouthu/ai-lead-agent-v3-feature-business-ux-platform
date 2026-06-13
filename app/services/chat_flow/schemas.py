from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any




@dataclass(slots=True)
class FlowStep:
    """
    Runtime representation of a flow step.
    """

    step_number: int

    field_name: str | None = None

    step_type: str = "question"

    # --------------------------------------------------
    # Question Step
    # --------------------------------------------------

    question_key: str | None = None

    question_text: str | None = None

    question_translations: dict[str, str] = field(
        default_factory=dict
    )

    required: bool = True

    options: list[dict] = field(
        default_factory=list
    )

    # --------------------------------------------------
    # Retrieval Step
    # --------------------------------------------------

    retrieval_config: dict[str, Any] = field(
        default_factory=dict
    )

    retrieval_result_key: str | None = None

    message_key: str | None = None

    fallback_key: str | None = None

    # --------------------------------------------------
    # Dynamic Inputs
    # --------------------------------------------------

    input_type: str | None = None

    dynamic_source: str | None = None
@dataclass(slots=True)
class FlowResponse:
    """
    Runtime response returned by FlowEngine.
    """

    message: str

    current_step: int

    total_steps: int

    options: list[dict] = field(
        default_factory=list
    )

    flow_session_id: int | None = None

    field_name: str | None = None

    step_type: str = "question"

    flow_completed: bool = False

    trigger_lead_capture: bool = False

    metadata: dict[str, Any] = field(
        default_factory=dict
    )


@dataclass(slots=True)
class StepValidationResult:
    """
    Validation result for a user answer.
    """

    is_valid: bool

    error_message: str | None = None


@dataclass(slots=True)
class FlowCompletionResult:
    """
    Returned when flow finishes.
    """

    flow_completed: bool

    trigger_lead_capture: bool

    collected_data: dict[str, Any]

    completion_message: str

@dataclass(slots=True)
class FlowAnswerResult:
    response: FlowResponse

    collected_data: dict[str, Any] = field(default_factory=dict)

@dataclass(slots=True)
class DynamicOptionResult:
    """
    Returned by DynamicOptionService.
    """

    source: str

    options: list[dict] = field(
        default_factory=list
    )