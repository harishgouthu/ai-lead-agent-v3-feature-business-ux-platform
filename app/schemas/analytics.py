from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AnalyticsResponse(BaseModel):
    id: int
    client_id: str
    date: date
    total_chats: int
    leads_captured: int
    total_tokens: int
    avg_retrieval_ms: int
    intent_breakdowns: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class IntentBreakdownResponse(BaseModel):
    date: date
    intent: str
    count: int
    avg_confidence: float


class AnalyticsListResponse(BaseModel):
    items: list[AnalyticsResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int


class IntentBreakdownListResponse(BaseModel):
    items: list[IntentBreakdownResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int
