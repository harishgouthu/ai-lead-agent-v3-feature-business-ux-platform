from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RetrievalTraceResponse(BaseModel):
    id: int
    session_id: str
    message_id: int
    client_id: str
    query_text: str
    intent: str | None
    fsm_state: str | None
    filters_applied: dict[str, Any]
    chunk_ids: list[Any]
    scores: list[Any]
    top_k: int
    retrieval_ms: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class IntentDecisionLogResponse(BaseModel):
    id: int
    session_id: str
    message_id: int
    client_id: str
    raw_message: str
    intent: str
    confidence: float
    runner_up: str | None
    runner_up_score: float | None
    fsm_state_before: str
    fsm_state_after: str
    classifier_ms: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RetrievalTraceListResponse(BaseModel):
    items: list[RetrievalTraceResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int


class IntentDecisionLogListResponse(BaseModel):
    items: list[IntentDecisionLogResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int
