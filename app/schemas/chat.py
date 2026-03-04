from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models import ChannelEnum, LeadFSMState, MessageRole


class ChatTokenRequest(BaseModel):
    session_external_id: str

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("session_external_id")
    @classmethod
    def validate_session_external_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("session_external_id is required")
        return value


class ChatTokenResponse(BaseModel):
    chat_token: str
    token_type: str = "chat"
    expires_in_seconds: int


class ChatRequest(BaseModel):
    message: str
    session_external_id: str
    channel: ChannelEnum = ChannelEnum.web

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("session_external_id")
    @classmethod
    def validate_session_external_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("session_external_id is required")
        return value

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message is required")
        return value


    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message is required")
        return value


class ChatMessageResponse(BaseModel):
    id: int
    session_id: str
    role: MessageRole
    content: str
    tokens_used: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ChatSessionResponse(BaseModel):
    id: str
    client_id: str
    channel: ChannelEnum
    external_id: str | None
    lead_fsm_state: LeadFSMState
    context_data: dict[str, Any]
    created_at: datetime
    last_active_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ChatResponse(BaseModel):
    session_id: str
    message: str
    intent: str | None = None
    lead_fsm_state: LeadFSMState
    retrieved_chunk_ids: list[int] = Field(default_factory=list)
    retrieval_trace_id: int | None = None


class ChatSessionListResponse(BaseModel):
    items: list[ChatSessionResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int


class ChatMessageListResponse(BaseModel):
    items: list[ChatMessageResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int
