from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models import ContentTypeEnum, DocumentStatus, IngestionStatus


class DocumentUploadRequest(BaseModel):
    client_id: str

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("client_id")
    @classmethod
    def validate_client_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("client_id is required")
        return value


class DocumentUploadResponse(BaseModel):
    document_id: int
    job_id: str
    status: IngestionStatus


class DocumentResponse(BaseModel):
    id: int
    client_id: str
    filename: str
    file_type: str
    status: DocumentStatus
    version: int
    chunk_count: int
    error_message: str | None
    uploaded_at: datetime
    processed_at: datetime | None
    deleted_at: datetime | None

    model_config = ConfigDict(from_attributes=True)

class DocumentChunkResponse(BaseModel):
    id: int
    document_id: int
    client_id: str
    chunk_index: int
    content: str                    # ← ADD THIS
    content_type: ContentTypeEnum
    section_title: str | None
    page_number: int | None
    language: str
    token_count: int
    created_at: datetime
    deleted_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class IngestionJobResponse(BaseModel):
    id: str
    document_id: int
    client_id: str
    status: IngestionStatus
    total_chunks: int
    processed_chunks: int
    attempt: int
    max_attempts: int
    started_at: datetime | None
    finished_at: datetime | None
    last_error: str | None

    model_config = ConfigDict(from_attributes=True)


class DocumentListResponse(BaseModel):
    items: list[DocumentResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int


class DocumentChunkListResponse(BaseModel):
    items: list[DocumentChunkResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int


class IngestionJobListResponse(BaseModel):
    items: list[IngestionJobResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int
