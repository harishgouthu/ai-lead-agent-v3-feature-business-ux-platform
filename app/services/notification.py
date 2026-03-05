from __future__ import annotations

"""
services/notification.py — Notification Delivery Service

Public API:
  notify_lead_captured(client_id, lead)      — entry point called by lead_fsm
  create_delivery(client, lead, session, db) — create pending delivery row
  send_delivery(delivery_id, db)             — attempt delivery by channel
  retry_delivery(delivery_id, db)            — reset + re-send a failed delivery
"""

import logging
import uuid
from ipaddress import AddressValueError, IPv4Address, IPv6Address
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
from app.db.session import AsyncSessionLocal
from app.services.email import email_service
from app.services.whatsapp import whatsapp_service

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 5
_BLOCKED_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
_BLOCKED_PREFIXES = ("169.254.", "10.", "192.168.")


# ── High-level entry point ─────────────────────────────────────────────────────

async def notify_lead_captured(client_id: str, lead: Lead) -> None:
    """
    Create and immediately send a notification delivery for a captured lead.

    Called by lead_fsm.transition_and_persist() after lead row is flushed.
    Opens its own DB session — intentionally isolated from the lead_fsm
    transaction so a notification failure never rolls back lead data.

    Never raises — all errors are logged.
    """
    try:
        async with AsyncSessionLocal() as db:
            client = (
                await db.execute(
                    select(Client).where(
                        Client.id == client_id,
                        Client.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()

            if client is None:
                logger.warning(
                    "notify_lead_captured: client not found or inactive: client_id=%s",
                    client_id,
                )
                return

            delivery = await create_delivery(
                client=client,
                lead=lead,
                session=None,
                db=db,
            )

            if delivery is None:
                return  # No notification config — already logged in create_delivery

            await db.commit()

        # Send in a fresh session — delivery row is now committed
        async with AsyncSessionLocal() as send_db:
            await send_delivery(delivery_id=delivery.id, db=send_db)
            await send_db.commit()

    except Exception as exc:
        logger.error(
            "notify_lead_captured failed (non-fatal): client_id=%s lead_id=%s error=%s",
            client_id, lead.id, exc,
        )


# ── Channel resolution ─────────────────────────────────────────────────────────

def _resolve_channel_and_recipient(
    client: Client,
) -> tuple[NotificationChannel, str] | None:
    config = client.notification_config or {}

    raw_channel = str(config.get("channel", "")).strip().lower()
    if raw_channel:
        try:
            channel = NotificationChannel(raw_channel)
        except ValueError:
            logger.warning(
                "Unsupported notification channel '%s' for client_id=%s",
                raw_channel, client.id,
            )
            return None
    elif config.get("email"):
        channel = NotificationChannel.email
    elif config.get("webhook_url"):
        channel = NotificationChannel.webhook
    elif config.get("whatsapp_number") or config.get("whatsapp"):
        channel = NotificationChannel.whatsapp
    else:
        logger.info("No notification config for client_id=%s", client.id)
        return None

    if channel == NotificationChannel.email:
        recipient = str(config.get("email", "")).strip()
    elif channel == NotificationChannel.webhook:
        recipient = str(config.get("webhook_url", "")).strip()
    else:
        recipient = str(
            config.get("whatsapp_number") or config.get("whatsapp") or ""
        ).strip()

    if not recipient:
        logger.warning(
            "Channel '%s' configured but recipient empty for client_id=%s",
            channel.value, client.id,
        )
        return None

    return channel, recipient


# ── Delivery creation ──────────────────────────────────────────────────────────

async def create_delivery(
    client: Client,
    lead: Lead,
    session: ChatSession | None,
    db: AsyncSession,
) -> NotificationDelivery | None:
    resolved = _resolve_channel_and_recipient(client)
    if resolved is None:
        return None

    channel, recipient = resolved
    delivery = NotificationDelivery(
        client_id=client.id,
        lead_id=lead.id,
        session_id=session.id if session else None,
        channel=channel,
        recipient=recipient,
        template_id="lead_captured",
        status=NotificationStatus.pending,
        attempt=0,
    )
    db.add(delivery)
    await db.flush()

    logger.info(
        "Delivery created: delivery_id=%s channel=%s client_id=%s lead_id=%s",
        delivery.id, channel.value, client.id, lead.id,
    )
    return delivery


# ── Channel senders ────────────────────────────────────────────────────────────

def _build_lead_summary(lead: Lead | None) -> str:
    if lead is None:
        return "A new lead was captured."
    return (
        f"New Lead Captured\n"
        f"Name: {lead.name}\n"
        f"Phone: {lead.phone}\n"
        f"Email: {lead.email or 'N/A'}\n"
        f"Requirement: {lead.requirement}\n"
        f"Source: {lead.source.value}"
    )


async def _send_email(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    if "@" not in delivery.recipient:
        raise ValueError(f"Invalid email recipient: {delivery.recipient!r}")
    await email_service.send_lead_notification(
        to_email=delivery.recipient,
        lead_summary=_build_lead_summary(lead),
        client_id=delivery.client_id,
    )
    return f"email-{uuid.uuid4().hex[:12]}", 202


def _validate_webhook_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError("Webhook URL must use HTTPS.")
    host = (parsed.hostname or "").lower().strip("[]")
    if not host:
        raise ValueError("Webhook URL has no hostname.")
    if host in _BLOCKED_HOSTS or any(host.startswith(p) for p in _BLOCKED_PREFIXES):
        raise ValueError(f"Webhook URL targets a blocked host: {host!r}")
    try:
        ip = IPv4Address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError(f"Webhook targets non-public IP: {host!r}")
    except AddressValueError:
        pass
    try:
        ip6 = IPv6Address(host)
        if ip6.is_private or ip6.is_loopback or ip6.is_link_local:
            raise ValueError(f"Webhook targets non-public IPv6: {host!r}")
    except AddressValueError:
        pass


async def _send_webhook(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    _validate_webhook_url(delivery.recipient)
    payload = {
        "event": "lead_captured",
        "delivery_id": delivery.id,
        "client_id": delivery.client_id,
        "lead_id": delivery.lead_id,
        "lead": {
            "id": lead.id if lead else None,
            "name": lead.name if lead else None,
            "phone": lead.phone if lead else None,
            "email": lead.email if lead else None,
            "requirement": lead.requirement if lead else None,
        },
    }
    async with httpx.AsyncClient(timeout=10.0) as http_client:
        response = await http_client.post(delivery.recipient, json=payload)
    if response.status_code >= 400:
        raise ValueError(f"Webhook HTTP {response.status_code}: {response.text[:200]}")
    provider_id = response.headers.get("x-request-id") or f"webhook-{uuid.uuid4().hex[:12]}"
    return provider_id, response.status_code


async def _send_whatsapp(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    if not delivery.recipient:
        raise ValueError("WhatsApp recipient is empty.")
    message_id = await whatsapp_service.send_text(
        to=delivery.recipient,
        text=_build_lead_summary(lead),
    )
    return message_id or f"wa-{uuid.uuid4().hex[:12]}", 200


# ── Core send ──────────────────────────────────────────────────────────────────

async def send_delivery(delivery_id: int, db: AsyncSession) -> NotificationDelivery:
    """Attempt delivery, update status. Never raises."""
    delivery = (
        await db.execute(
            select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
        )
    ).scalar_one_or_none()

    if delivery is None:
        raise ValueError(f"Notification delivery not found: {delivery_id}")

    if delivery.status == NotificationStatus.sent:
        return delivery

    if delivery.attempt >= _MAX_ATTEMPTS and delivery.status == NotificationStatus.failed:
        logger.warning(
            "Delivery at max attempts — skipping: delivery_id=%s", delivery_id
        )
        return delivery

    lead: Lead | None = None
    if delivery.lead_id is not None:
        lead = (
            await db.execute(select(Lead).where(Lead.id == delivery.lead_id))
        ).scalar_one_or_none()

    delivery.attempt += 1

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

        logger.info(
            "Notification sent: delivery_id=%s channel=%s attempt=%d",
            delivery_id, delivery.channel.value, delivery.attempt,
        )

    except Exception as exc:
        delivery.last_error = str(exc)
        delivery.http_status = None
        delivery.status = NotificationStatus.failed
        log_fn = logger.error if delivery.attempt >= _MAX_ATTEMPTS else logger.warning
        log_fn(
            "Notification failed: delivery_id=%s attempt=%d/%d error=%s",
            delivery_id, delivery.attempt, _MAX_ATTEMPTS, exc,
        )

    await db.flush()
    return delivery


# ── Retry ──────────────────────────────────────────────────────────────────────

async def retry_delivery(delivery_id: int, db: AsyncSession) -> NotificationDelivery:
    """Reset a failed delivery and immediately re-send."""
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

    return await send_delivery(delivery_id=delivery_id, db=db)