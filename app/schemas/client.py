from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, EmailStr

from app.db.models import (
    LeadCaptureMode,
    BusinessCategory,
)

class QuickAction(BaseModel):
    id: str | None = None
    value: str
    translations: dict[str, str] = Field(default_factory=dict)
    icon: str | None = None
    action_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

class ClientCreate(BaseModel):
    name: str
    owner_email: EmailStr

    slug: str | None = None

    # Bot configuration
    system_prompt: str = ""
    bot_tone: str = "professional"
    language: str = "en"

    fallback_message: str = (
        "Our team will contact you soon."
    )

    lead_capture_mode: LeadCaptureMode = (
        LeadCaptureMode.intent
    )

    required_lead_fields: list[str] = Field(
        default_factory=list
    )

    working_hours: dict[str, Any] = Field(
        default_factory=dict
    )

    notification_config: dict[str, Any] = Field(
        default_factory=dict
    )

    allowed_origins: list[str] = Field(
        default_factory=list
    )

    # Business Profile

    business_category: BusinessCategory = (
        BusinessCategory.custom
    )

    supported_languages: list[str] = Field(
        default_factory=lambda: ["en"]
    )

    business_phone: str | None = None

    business_email: EmailStr | None = None

    website_url: str | None = None

    logo_url: str | None = None

    theme_color: str | None = None

    quick_actions: list[QuickAction] = Field(default_factory=list)

    selected_flow_template_ids: list[int] = Field(
        default_factory=list
    )

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

class ClientUpdate(BaseModel):
    name: str | None = None
    slug: str | None = None

    system_prompt: str | None = None
    bot_tone: str | None = None
    language: str | None = None
    fallback_message: str | None = None
    llm_settings: dict[str, Any] | None = None
    lead_capture_mode: LeadCaptureMode | None = None

    required_lead_fields: list[str] | None = None

    working_hours: dict[str, Any] | None = None

    notification_config: dict[str, Any] | None = None

    allowed_origins: list[str] | None = None

    is_active: bool | None = None

    business_category: BusinessCategory | None = None

    supported_languages: list[str] | None = None

    business_phone: str | None = None

    business_email: EmailStr | None = None

    website_url: str | None = None

    logo_url: str | None = None

    theme_color: str | None = None

    quick_actions: list[QuickAction] | None = None
    selected_flow_template_ids: list[int] | None = None
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )

class ClientResponse(BaseModel):
    id: str
    name: str
    slug: str

    # Bot Configuration
    system_prompt: str
    bot_tone: str
    language: str
    fallback_message: str
    llm_settings: dict[str, Any] | None = None
    lead_capture_mode: LeadCaptureMode

    required_lead_fields: list[str]
    working_hours: dict[str, Any]
    notification_config: dict[str, Any]
    allowed_origins: list[str]

    # Business Profile
    business_category: BusinessCategory
    supported_languages: list[str]

    business_phone: str | None = None
    business_email: EmailStr | None = None

    website_url: str | None = None
    logo_url: str | None = None

    theme_color: str | None = None

    quick_actions: list[QuickAction] = Field(default_factory=list)

    # Optional Flow Configuration
    default_flow_template_id: int | None = None

    is_active: bool

    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    model_config = ConfigDict(
        from_attributes=True
    )


class ClientListResponse(BaseModel):
    items: list[ClientResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int


class ClientOut(BaseModel):
    id: str
    name: str
    slug: str | None = None
    fallback_message: str

    model_config = ConfigDict(from_attributes=True)
