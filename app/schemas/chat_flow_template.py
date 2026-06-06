from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ChatFlowTemplateListItem(BaseModel):
    model_config = ConfigDict(
        from_attributes=True
    )

    id: int

    business_category: str

    flow_name: str

    display_name: str

    description: str | None = None

    flow_type: str

    total_steps: int

    priority: int

    is_recommended: bool

    trigger_quick_actions: list[str]

    supported_languages: list[str]


class ChatFlowTemplateListResponse(
    BaseModel
):
    items: list[
        ChatFlowTemplateListItem
    ]


class ChatFlowTemplateDetailResponse(
    BaseModel
):
    model_config = ConfigDict(
        from_attributes=True
    )

    id: int

    business_category: str

    flow_name: str

    display_name: str

    description: str | None = None

    flow_type: str

    version: int

    total_steps: int

    priority: int

    is_recommended: bool

    greeting_message: str

    completion_message: str

    fallback_message: str

    trigger_quick_actions: list[str]

    trigger_intent_types: list[str]

    trigger_keywords: list[str]

    required_lead_fields: list[str]

    supported_languages: list[str]

    auto_trigger_lead_capture: bool

    steps: list[dict]

    created_at: datetime

    updated_at: datetime