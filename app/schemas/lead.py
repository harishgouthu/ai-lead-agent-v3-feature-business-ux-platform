from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models import ChannelEnum, LeadStatus


class LeadResponse(BaseModel):
    id: int
    client_id: str
    session_id: str | None
    name: str
    phone: str
    email: str | None
    requirement: str
    source: ChannelEnum
    status: LeadStatus
    captured_at: datetime
    updated_at: datetime
    notes: str | None

    model_config = ConfigDict(from_attributes=True)


class LeadStatusUpdateRequest(BaseModel):
    status: LeadStatus
    notes: str | None = None

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class LeadFlowEventResponse(BaseModel):
    id: int
    session_id: str
    client_id: str
    lead_id: int | None
    event_type: str
    from_state: str
    to_state: str
    field_name: str | None
    field_value: str | None
    payload: dict[str, Any]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class LeadListResponse(BaseModel):
    items: list[LeadResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int


class LeadFlowEventListResponse(BaseModel):
    items: list[LeadFlowEventResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int
