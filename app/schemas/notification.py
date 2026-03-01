from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import NotificationChannel, NotificationStatus


class NotificationDeliveryResponse(BaseModel):
    id: int
    client_id: str
    lead_id: int | None
    session_id: str | None
    channel: NotificationChannel
    recipient: str
    template_id: str | None
    status: NotificationStatus
    attempt: int
    last_error: str | None
    provider_msg_id: str | None
    http_status: int | None
    scheduled_at: datetime | None
    sent_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class NotificationRetryResponse(BaseModel):
    id: int
    status: NotificationStatus
    attempt: int
    updated_at: datetime


class NotificationDeliveryListResponse(BaseModel):
    items: list[NotificationDeliveryResponse] = Field(default_factory=list)
    total: int
    skip: int
    limit: int
