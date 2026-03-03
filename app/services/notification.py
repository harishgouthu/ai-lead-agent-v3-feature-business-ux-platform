from __future__ import annotations

import uuid
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ChatSession,
    Client,
    Lead,
    NotificationChannel,
    NotificationDelivery,
    NotificationStatus,
    utcnow,
)


def _resolve_channel_and_recipient(client: Client) -> tuple[NotificationChannel, str]:
    config = client.notification_config or {}

    raw_channel = str(config.get("channel", "")).strip().lower()
    if raw_channel:
        try:
            channel = NotificationChannel(raw_channel)
        except ValueError as exc:
            raise ValueError(f"Unsupported notification channel: {raw_channel}") from exc
    elif config.get("email"):
        channel = NotificationChannel.email
    elif config.get("webhook_url"):
        channel = NotificationChannel.webhook
    elif config.get("whatsapp") or config.get("whatsapp_number"):
        channel = NotificationChannel.whatsapp
    else:
        channel = NotificationChannel.email

    if channel == NotificationChannel.email:
        recipient = str(config.get("email", "")).strip()
    elif channel == NotificationChannel.webhook:
        recipient = str(config.get("webhook_url", "")).strip()
    else:
        recipient = str(config.get("whatsapp_number") or config.get("whatsapp") or "").strip()

    if not recipient:
        raise ValueError("Notification recipient is not configured")

    return channel, recipient


async def create_delivery(
    client: Client,
    lead: Lead,
    session: ChatSession | None,
    db: AsyncSession,
) -> NotificationDelivery:
    """Create NotificationDelivery row in pending status from client config."""
    channel, recipient = _resolve_channel_and_recipient(client)

    delivery = NotificationDelivery(
        client_id=client.id,
        lead_id=lead.id,
        session_id=session.id if session else None,
        channel=channel,
        recipient=recipient,
        template_id="lead_captured",
        status=NotificationStatus.pending,
    )
    db.add(delivery)
    await db.flush()
    return delivery


async def _send_email(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    # Stub sender for now; integration can swap with SMTP provider.
    if "@" not in delivery.recipient:
        raise ValueError("Invalid email recipient")
    _ = lead
    return (f"email-{uuid.uuid4().hex[:12]}", 202)


def _validate_webhook_target(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError("Webhook URL must use HTTPS")
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        raise ValueError("Webhook URL must not target localhost")


async def _send_webhook(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    _validate_webhook_target(delivery.recipient)

    payload = {
        "delivery_id": delivery.id,
        "client_id": delivery.client_id,
        "lead_id": delivery.lead_id,
        "session_id": delivery.session_id,
        "recipient": delivery.recipient,
        "template_id": delivery.template_id,
        "lead": {
            "id": lead.id if lead else None,
            "name": lead.name if lead else None,
            "phone": lead.phone if lead else None,
            "email": lead.email if lead else None,
            "requirement": lead.requirement if lead else None,
        },
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(delivery.recipient, json=payload)
    if response.status_code >= 400:
        raise ValueError(f"Webhook send failed: HTTP {response.status_code}")
    provider_id = response.headers.get("x-request-id") or f"webhook-{uuid.uuid4().hex[:12]}"
    return provider_id, response.status_code


async def _send_whatsapp(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    # Stub sender for now; can be replaced with Meta API call.
    if not delivery.recipient:
        raise ValueError("Invalid WhatsApp recipient")
    _ = lead
    return (f"wa-{uuid.uuid4().hex[:12]}", 202)


async def send_delivery(delivery_id: int, db: AsyncSession) -> NotificationDelivery:
    """Attempt delivery by channel, update status/attempts/error, never raise on terminal failures."""
    delivery = (
        await db.execute(
            select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
        )
    ).scalar_one_or_none()
    if delivery is None:
        raise ValueError(f"Notification delivery not found: {delivery_id}")

    if delivery.attempt >= 5 and delivery.status == NotificationStatus.failed:
        return delivery

    lead = None
    if delivery.lead_id is not None:
        lead = (
            await db.execute(select(Lead).where(Lead.id == delivery.lead_id))
        ).scalar_one_or_none()

    try:
        if delivery.channel == NotificationChannel.email:
            provider_msg_id, http_status = await _send_email(delivery, lead)
        elif delivery.channel == NotificationChannel.webhook:
            provider_msg_id, http_status = await _send_webhook(delivery, lead)
        elif delivery.channel == NotificationChannel.whatsapp:
            provider_msg_id, http_status = await _send_whatsapp(delivery, lead)
        else:
            raise ValueError(f"Unsupported channel: {delivery.channel}")

        delivery.status = NotificationStatus.sent
        delivery.sent_at = utcnow()
        delivery.provider_msg_id = provider_msg_id
        delivery.http_status = http_status
        delivery.last_error = None
        await db.flush()
        return delivery

    except Exception as exc:
        delivery.attempt += 1
        delivery.last_error = str(exc)
        delivery.status = NotificationStatus.failed
        delivery.http_status = None

        # Terminal state after 5 attempts: keep failed, do not raise.
        if delivery.attempt >= 5:
            await db.flush()
            return delivery

        await db.flush()
        return delivery


async def retry_delivery(delivery_id: int, db: AsyncSession) -> NotificationDelivery:
    """Reset a failed delivery back to pending for retry endpoint."""
    delivery = (
        await db.execute(
            select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
        )
    ).scalar_one_or_none()
    if delivery is None:
        raise ValueError(f"Notification delivery not found: {delivery_id}")

    delivery.status = NotificationStatus.pending
    delivery.last_error = None
    await db.flush()
    return delivery


async def notify_new_lead(client_id: str, lead_data: dict[str, str]) -> None:
    """Backward-compatible notification hook for legacy lead FSM flow."""
    _ = (client_id, lead_data)
    return None
