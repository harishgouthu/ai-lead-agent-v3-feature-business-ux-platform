from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.models import BusinessCategory


BusinessTemplateSource = Literal["system", "client"]
FlowSource = Literal["system", "client"]


class FlowBuilderBusinessTemplateBase(BaseModel):
    display_name: str = Field(min_length=1, max_length=100)
    category: BusinessCategory = BusinessCategory.custom
    description: str | None = None
    conversation_mode: Literal["guided", "open", "hybrid"] = "hybrid"
    quick_actions: list[Any] = Field(default_factory=list)
    supported_languages: list[str] = Field(default_factory=lambda: ["en"])
    required_lead_fields: list[str] = Field(default_factory=list)
    bot_tone: Literal["professional", "friendly", "formal"] = "professional"
    greeting_message: str = "Hello! How can I help you today?"
    lead_trigger_message: str = "Let me connect you with our team!"
    post_lead_message: str = "Thank you! Our team will contact you shortly."
    fallback_message: str = "I don't have that information. Let me connect you with our team."
    default_system_prompt: str = ""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("supported_languages")
    @classmethod
    def supported_languages_must_be_unique(cls, value: list[str]) -> list[str]:
        normalized = [item.strip().lower() for item in value if item.strip()]
        if not normalized:
            raise ValueError("At least one supported language is required.")
        if len(normalized) != len(set(normalized)):
            raise ValueError("Supported languages must be unique.")
        return normalized


class BusinessTemplateCreateRequest(FlowBuilderBusinessTemplateBase):
    source_system_template_id: int | None = None


class BusinessTemplateUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    category: BusinessCategory | None = None
    description: str | None = None
    conversation_mode: Literal["guided", "open", "hybrid"] | None = None
    quick_actions: list[Any] | None = None
    supported_languages: list[str] | None = None
    required_lead_fields: list[str] | None = None
    bot_tone: Literal["professional", "friendly", "formal"] | None = None
    greeting_message: str | None = None
    lead_trigger_message: str | None = None
    post_lead_message: str | None = None
    fallback_message: str | None = None
    default_system_prompt: str | None = None

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("supported_languages")
    @classmethod
    def supported_languages_must_be_unique(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        normalized = [item.strip().lower() for item in value if item.strip()]
        if not normalized:
            raise ValueError("At least one supported language is required.")
        if len(normalized) != len(set(normalized)):
            raise ValueError("Supported languages must be unique.")
        return normalized


class BusinessTemplateSummary(BaseModel):
    id: str
    source: BusinessTemplateSource
    category: str
    display_name: str
    description: str | None = None
    conversation_mode: str
    quick_actions: list[Any]
    supported_languages: list[str]
    required_lead_fields: list[str]
    bot_tone: str
    is_active: bool
    updated_at: datetime | None = None


class BusinessTemplateDetail(BusinessTemplateSummary):
    greeting_message: str
    lead_trigger_message: str
    post_lead_message: str
    fallback_message: str
    default_system_prompt: str


class BusinessTemplateListResponse(BaseModel):
    system_templates: list[BusinessTemplateSummary]
    my_templates: list[BusinessTemplateSummary]


class FlowStep(BaseModel):
    step_number: int = Field(ge=1)
    type: str | None = None
    step_type: str | None = None
    field_name: str | None = None
    question_key: str | None = None
    question_text: str | None = None
    question_translations: dict[str, str] = Field(default_factory=dict)
    input_type: str | None = None
    required: bool = False
    options: list[Any] = Field(default_factory=list)
    dynamic_source: str | None = None
    retrieval: dict[str, Any] | None = None
    retrieval_config: dict[str, Any] | None = None
    retrieval_result_key: str | None = None
    message_key: str | None = None
    fallback_key: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    @model_validator(mode="after")
    def validate_question_step(self) -> "FlowStep":
        step_type = (self.step_type or self.type or "question").strip().lower()
        has_question = bool(self.question_key or self.question_text or self.question_translations)
        if step_type == "question" and not has_question:
            raise ValueError("Question steps require question_key, question_text, or question_translations.")
        values: list[str] = []
        for option in self.options:
            if isinstance(option, str):
                values.append(option.strip().lower())
            elif isinstance(option, dict):
                raw_value = option.get("value") or option.get("label")
                if raw_value is not None:
                    values.append(str(raw_value).strip().lower())
        non_empty = [value for value in values if value]
        if len(non_empty) != len(set(non_empty)):
            raise ValueError("Option values must be unique within a step.")
        return self


class FlowTemplateBase(BaseModel):
    flow_name: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_\- ]*$")
    display_name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    flow_type: Literal["guided", "hybrid", "open"] = "guided"
    trigger_quick_actions: list[str] = Field(default_factory=list)
    trigger_intent_types: list[str] = Field(default_factory=list)
    trigger_keywords: list[str] = Field(default_factory=list)
    steps: list[FlowStep] = Field(default_factory=list)
    greeting_message: str = "Hello! Let me help you."
    completion_message: str = "Thank you! Let me connect you with our team."
    fallback_message: str = "I didn't understand. Please select from the options."
    auto_trigger_lead_capture: bool = True
    required_lead_fields: list[str] = Field(default_factory=list)
    supported_languages: list[str] = Field(default_factory=lambda: ["en"])
    priority: int = Field(default=1, ge=1, le=10)
    is_recommended: bool = False

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("trigger_keywords", "trigger_quick_actions", "trigger_intent_types")
    @classmethod
    def list_items_must_be_clean_and_unique(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value if item.strip()]
        if len(normalized) != len({item.lower() for item in normalized}):
            raise ValueError("Values must be unique.")
        if any(len(item) > 100 for item in normalized):
            raise ValueError("Values must be 100 characters or fewer.")
        return normalized

    @field_validator("supported_languages")
    @classmethod
    def supported_languages_must_be_unique(cls, value: list[str]) -> list[str]:
        normalized = [item.strip().lower() for item in value if item.strip()]
        if not normalized:
            raise ValueError("At least one supported language is required.")
        if len(normalized) != len(set(normalized)):
            raise ValueError("Supported languages must be unique.")
        return normalized

    @model_validator(mode="after")
    def step_numbers_must_be_unique(self) -> "FlowTemplateBase":
        numbers = [step.step_number for step in self.steps]
        if len(numbers) != len(set(numbers)):
            raise ValueError("Step numbers must be unique.")
        if numbers and sorted(numbers) != list(range(1, len(numbers) + 1)):
            raise ValueError("Step numbers must be sequential starting at 1.")
        return self


class FlowCreateRequest(FlowTemplateBase):
    pass


class FlowUpdateRequest(BaseModel):
    flow_name: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_\- ]*$")
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    flow_type: Literal["guided", "hybrid", "open"] | None = None
    trigger_quick_actions: list[str] | None = None
    trigger_intent_types: list[str] | None = None
    trigger_keywords: list[str] | None = None
    steps: list[FlowStep] | None = None
    greeting_message: str | None = None
    completion_message: str | None = None
    fallback_message: str | None = None
    auto_trigger_lead_capture: bool | None = None
    required_lead_fields: list[str] | None = None
    supported_languages: list[str] | None = None
    priority: int | None = Field(default=None, ge=1, le=10)
    is_recommended: bool | None = None

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("trigger_keywords", "trigger_quick_actions", "trigger_intent_types")
    @classmethod
    def list_items_must_be_clean_and_unique(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        normalized = [item.strip() for item in value if item.strip()]
        if len(normalized) != len({item.lower() for item in normalized}):
            raise ValueError("Values must be unique.")
        if any(len(item) > 100 for item in normalized):
            raise ValueError("Values must be 100 characters or fewer.")
        return normalized

    @field_validator("supported_languages")
    @classmethod
    def supported_languages_must_be_unique(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        normalized = [item.strip().lower() for item in value if item.strip()]
        if not normalized:
            raise ValueError("At least one supported language is required.")
        if len(normalized) != len(set(normalized)):
            raise ValueError("Supported languages must be unique.")
        return normalized

    @field_validator("steps")
    @classmethod
    def step_numbers_must_be_unique(cls, value: list[FlowStep] | None) -> list[FlowStep] | None:
        if value is None:
            return value
        numbers = [step.step_number for step in value]
        if len(numbers) != len(set(numbers)):
            raise ValueError("Step numbers must be unique.")
        if numbers and sorted(numbers) != list(range(1, len(numbers) + 1)):
            raise ValueError("Step numbers must be sequential starting at 1.")
        return value


class FlowSummary(BaseModel):
    id: int
    source: FlowSource
    business_category: str
    flow_name: str
    display_name: str
    description: str | None = None
    flow_type: str
    total_steps: int
    priority: int
    is_recommended: bool
    is_active: bool
    is_published: bool
    trigger_quick_actions: list[str]
    supported_languages: list[str]
    updated_at: datetime


class FlowDetail(FlowSummary):
    version: int
    greeting_message: str
    completion_message: str
    fallback_message: str
    trigger_intent_types: list[str]
    trigger_keywords: list[str]
    required_lead_fields: list[str]
    auto_trigger_lead_capture: bool
    steps: list[dict[str, Any]]
    created_at: datetime


class FlowListResponse(BaseModel):
    system_flows: list[FlowSummary]
    client_flows: list[FlowSummary]


class DashboardStats(BaseModel):
    system_template_count: int
    my_template_count: int
    system_flow_count: int
    client_flow_count: int
    published_flow_count: int
    draft_flow_count: int


class FlowBuilderDashboardResponse(BaseModel):
    system_business_templates: list[BusinessTemplateSummary]
    my_business_templates: list[BusinessTemplateSummary]
    recently_edited_flows: list[FlowSummary]
    statistics: DashboardStats


class TranslateRequest(BaseModel):
    text: str = Field(min_length=1)
    source_language: str = Field(default="en", min_length=2, max_length=16)
    target_languages: list[str] = Field(min_length=1)
    overwrite: bool = False
    existing_translations: dict[str, str] = Field(default_factory=dict)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TranslateResponse(BaseModel):
    source_language: str
    text: str
    translations: dict[str, str]


class StepCreateRequest(BaseModel):
    step: FlowStep
    position: int | None = Field(default=None, ge=1)
    expected_version: int | None = Field(default=None, ge=1)

    model_config = ConfigDict(extra="forbid")


class StepUpdateRequest(BaseModel):
    step: FlowStep
    expected_version: int | None = Field(default=None, ge=1)

    model_config = ConfigDict(extra="forbid")


class StepReorderRequest(BaseModel):
    step_numbers: list[int] = Field(min_length=1)
    expected_version: int | None = Field(default=None, ge=1)

    model_config = ConfigDict(extra="forbid")

    @field_validator("step_numbers")
    @classmethod
    def step_numbers_must_be_unique(cls, value: list[int]) -> list[int]:
        if len(value) != len(set(value)):
            raise ValueError("Step numbers must be unique.")
        if any(number < 1 for number in value):
            raise ValueError("Step numbers must be positive.")
        return value


class StepListResponse(BaseModel):
    flow_id: int
    flow_version: int
    total_steps: int
    steps: list[dict[str, Any]]
    metadata: dict[str, Any] = Field(default_factory=dict)


class StepMutationResponse(StepListResponse):
    updated_step: dict[str, Any] | None = None


class FlowValidationIssue(BaseModel):
    code: str
    message: str
    step_number: int | None = None
    field: str | None = None
    severity: Literal["error", "warning"] = "error"


class FlowValidationResponse(BaseModel):
    valid: bool
    errors: list[FlowValidationIssue] = Field(default_factory=list)
    warnings: list[FlowValidationIssue] = Field(default_factory=list)


class FlowPreviewRequest(BaseModel):
    language: str = Field(default="en", min_length=2, max_length=16)
    variables: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(extra="forbid")


class FlowPreviewResponse(BaseModel):
    flow_id: int
    flow_version: int
    execution_graph: dict[str, Any]
    ordered_steps: list[dict[str, Any]]
    rendered_questions: list[dict[str, Any]]
    rendered_options: list[dict[str, Any]]
    retrieval_summary: list[dict[str, Any]]
    estimated_execution_path: list[int]


class FlowTestRequest(BaseModel):
    language: str = Field(default="en", min_length=2, max_length=16)
    current_step: int | None = Field(default=None, ge=1)
    answer: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    trigger: str | None = None

    model_config = ConfigDict(extra="forbid")


class FlowTestResponse(BaseModel):
    matched_flow: FlowSummary
    current_step: dict[str, Any] | None = None
    next_step: dict[str, Any] | None = None
    variables: dict[str, Any]
    retrieval_query: str | None = None
    retrieval_configuration: dict[str, Any] | None = None
    rendered_response: str | None = None
    rendered_options: list[dict[str, Any]] = Field(default_factory=list)
    validation_result: FlowValidationResponse
    execution_trace: list[dict[str, Any]] = Field(default_factory=list)


class StepTypeMetadata(BaseModel):
    id: str
    display_name: str
    description: str
    category: str
    icon: str
    color: str
    supported_fields: list[str]
    validation_rules: dict[str, Any]
    runtime_supported: bool
    coming_soon: bool


class StepTypeRegistryResponse(BaseModel):
    step_types: list[StepTypeMetadata]


class FlowStatisticsResponse(BaseModel):
    flow_id: int
    total_steps: int
    question_count: int
    retrieval_count: int
    estimated_completion: dict[str, Any]
    validation_status: FlowValidationResponse


class FlowDependenciesResponse(BaseModel):
    flow_id: int
    business_template: BusinessTemplateSummary
    dynamic_sources: list[str] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    retrieval_sources: list[str] = Field(default_factory=list)
    future_api_dependencies: list[dict[str, Any]] = Field(default_factory=list)


class FlowSearchResponse(BaseModel):
    flows: list[FlowSummary]
    total: int


class BusinessTemplateExportResponse(BaseModel):
    business_template: dict[str, Any]
    flows: list[dict[str, Any]]
    steps: dict[str, list[dict[str, Any]]]


class BusinessTemplateImportRequest(BaseModel):
    business_template: dict[str, Any]
    flows: list[dict[str, Any]] = Field(default_factory=list)
    steps: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)

    model_config = ConfigDict(extra="forbid")


QuestionStep = FlowStep
RetrievalStep = FlowStep
MessageStep = FlowStep
ConfirmationStep = FlowStep
ConditionStep = FlowStep
ApiCallStep = FlowStep
LeadCaptureStep = FlowStep
HumanHandoffStep = FlowStep
WebhookStep = FlowStep
JumpStep = FlowStep
DelayStep = FlowStep
VariableStep = FlowStep
EndStep = FlowStep
PaymentStep = FlowStep
AppointmentStep = FlowStep
