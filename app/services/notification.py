# from __future__ import annotations
#
# import uuid
# from urllib.parse import urlparse
#
# import httpx
# from sqlalchemy import select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.db.models import (
#     ChatSession,
#     Client,
#     Lead,
#     NotificationChannel,
#     NotificationDelivery,
#     NotificationStatus,
#     utcnow,
# )
#
#
# def _resolve_channel_and_recipient(client: Client) -> tuple[NotificationChannel, str]:
#     config = client.notification_config or {}
#
#     raw_channel = str(config.get("channel", "")).strip().lower()
#     if raw_channel:
#         try:
#             channel = NotificationChannel(raw_channel)
#         except ValueError as exc:
#             raise ValueError(f"Unsupported notification channel: {raw_channel}") from exc
#     elif config.get("email"):
#         channel = NotificationChannel.email
#     elif config.get("webhook_url"):
#         channel = NotificationChannel.webhook
#     elif config.get("whatsapp") or config.get("whatsapp_number"):
#         channel = NotificationChannel.whatsapp
#     else:
#         channel = NotificationChannel.email
#
#     if channel == NotificationChannel.email:
#         recipient = str(config.get("email", "")).strip()
#     elif channel == NotificationChannel.webhook:
#         recipient = str(config.get("webhook_url", "")).strip()
#     else:
#         recipient = str(config.get("whatsapp_number") or config.get("whatsapp") or "").strip()
#
#     if not recipient:
#         raise ValueError("Notification recipient is not configured")
#
#     return channel, recipient
#
#
# async def create_delivery(
#     client: Client,
#     lead: Lead,
#     session: ChatSession | None,
#     db: AsyncSession,
# ) -> NotificationDelivery:
#     """Create NotificationDelivery row in pending status from client config."""
#     channel, recipient = _resolve_channel_and_recipient(client)
#
#     delivery = NotificationDelivery(
#         client_id=client.id,
#         lead_id=lead.id,
#         session_id=session.id if session else None,
#         channel=channel,
#         recipient=recipient,
#         template_id="lead_captured",
#         status=NotificationStatus.pending,
#     )
#     db.add(delivery)
#     await db.flush()
#     return delivery
#
#
# async def _send_email(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
#     # Stub sender for now; integration can swap with SMTP provider.
#     if "@" not in delivery.recipient:
#         raise ValueError("Invalid email recipient")
#     _ = lead
#     return (f"email-{uuid.uuid4().hex[:12]}", 202)
#
#
# def _validate_webhook_target(url: str) -> None:
#     parsed = urlparse(url)
#     if parsed.scheme.lower() != "https":
#         raise ValueError("Webhook URL must use HTTPS")
#     host = (parsed.hostname or "").lower()
#     if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
#         raise ValueError("Webhook URL must not target localhost")
#
#
# async def _send_webhook(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
#     _validate_webhook_target(delivery.recipient)
#
#     payload = {
#         "delivery_id": delivery.id,
#         "client_id": delivery.client_id,
#         "lead_id": delivery.lead_id,
#         "session_id": delivery.session_id,
#         "recipient": delivery.recipient,
#         "template_id": delivery.template_id,
#         "lead": {
#             "id": lead.id if lead else None,
#             "name": lead.name if lead else None,
#             "phone": lead.phone if lead else None,
#             "email": lead.email if lead else None,
#             "requirement": lead.requirement if lead else None,
#         },
#     }
#     async with httpx.AsyncClient(timeout=10.0) as client:
#         response = await client.post(delivery.recipient, json=payload)
#     if response.status_code >= 400:
#         raise ValueError(f"Webhook send failed: HTTP {response.status_code}")
#     provider_id = response.headers.get("x-request-id") or f"webhook-{uuid.uuid4().hex[:12]}"
#     return provider_id, response.status_code
#
#
# async def _send_whatsapp(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
#     # Stub sender for now; can be replaced with Meta API call.
#     if not delivery.recipient:
#         raise ValueError("Invalid WhatsApp recipient")
#     _ = lead
#     return (f"wa-{uuid.uuid4().hex[:12]}", 202)
#
#
# async def send_delivery(delivery_id: int, db: AsyncSession) -> NotificationDelivery:
#     """Attempt delivery by channel, update status/attempts/error, never raise on terminal failures."""
#     delivery = (
#         await db.execute(
#             select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
#         )
#     ).scalar_one_or_none()
#     if delivery is None:
#         raise ValueError(f"Notification delivery not found: {delivery_id}")
#
#     if delivery.attempt >= 5 and delivery.status == NotificationStatus.failed:
#         return delivery
#
#     lead = None
#     if delivery.lead_id is not None:
#         lead = (
#             await db.execute(select(Lead).where(Lead.id == delivery.lead_id))
#         ).scalar_one_or_none()
#
#     try:
#         if delivery.channel == NotificationChannel.email:
#             provider_msg_id, http_status = await _send_email(delivery, lead)
#         elif delivery.channel == NotificationChannel.webhook:
#             provider_msg_id, http_status = await _send_webhook(delivery, lead)
#         elif delivery.channel == NotificationChannel.whatsapp:
#             provider_msg_id, http_status = await _send_whatsapp(delivery, lead)
#         else:
#             raise ValueError(f"Unsupported channel: {delivery.channel}")
#
#         delivery.status = NotificationStatus.sent
#         delivery.sent_at = utcnow()
#         delivery.provider_msg_id = provider_msg_id
#         delivery.http_status = http_status
#         delivery.last_error = None
#         await db.flush()
#         return delivery
#
#     except Exception as exc:
#         delivery.attempt += 1
#         delivery.last_error = str(exc)
#         delivery.status = NotificationStatus.failed
#         delivery.http_status = None
#
#         # Terminal state after 5 attempts: keep failed, do not raise.
#         if delivery.attempt >= 5:
#             await db.flush()
#             return delivery
#
#         await db.flush()
#         return delivery
#
#
# async def retry_delivery(delivery_id: int, db: AsyncSession) -> NotificationDelivery:
#     """Reset a failed delivery back to pending for retry endpoint."""
#     delivery = (
#         await db.execute(
#             select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
#         )
#     ).scalar_one_or_none()
#     if delivery is None:
#         raise ValueError(f"Notification delivery not found: {delivery_id}")
#
#     delivery.status = NotificationStatus.pending
#     delivery.last_error = None
#     await db.flush()
#     return delivery
#
#
# async def notify_new_lead(client_id: str, lead_data: dict[str, str]) -> None:
#     """Backward-compatible notification hook for legacy lead FSM flow."""
#     _ = (client_id, lead_data)
#     return None



from __future__ import annotations

"""
services/notification.py — Notification Delivery Service

Handles outbound notifications triggered by lead capture.
Supports three channels: email (Brevo), webhook (HTTPS POST), WhatsApp.

Public API:
  create_delivery(client, lead, session, db) — create pending delivery row
  send_delivery(delivery_id, db)             — attempt delivery by channel
  retry_delivery(delivery_id, db)            — reset + re-send a failed delivery

Channel routing is driven by client.notification_config:
  { "channel": "email",   "email": "owner@example.com" }
  { "channel": "webhook", "webhook_url": "https://..." }
  { "channel": "whatsapp","whatsapp_number": "+91..." }

If "channel" key is absent, auto-detected from whichever key is present.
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
from app.services.email import EmailServiceError, email_service
from app.services.whatsapp import whatsapp_service

logger = logging.getLogger(__name__)

# Maximum delivery attempts before permanently failing
_MAX_ATTEMPTS = 5

# SSRF-blocked IP ranges (incomplete list — use a library for production hardening)
_BLOCKED_HOSTS = {
    "localhost", "127.0.0.1", "::1", "0.0.0.0",
}
_BLOCKED_PREFIXES = ("169.254.", "10.", "192.168.")  # link-local + private ranges


# ── Channel + recipient resolution ────────────────────────────────────────────

def _resolve_channel_and_recipient(client: Client) -> tuple[NotificationChannel, str] | None:
    """
    Resolve notification channel and recipient from client.notification_config.

    Returns (channel, recipient) or None if not configured.
    Logs a warning instead of raising — missing config is not a fatal error.
    """
    config = client.notification_config or {}

    # Explicit channel key takes priority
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
        logger.info(
            "No notification config found for client_id=%s — skipping delivery.",
            client.id,
        )
        return None

    # Resolve recipient by channel
    if channel == NotificationChannel.email:
        recipient = str(config.get("email", "")).strip()
    elif channel == NotificationChannel.webhook:
        recipient = str(config.get("webhook_url", "")).strip()
    else:
        recipient = str(config.get("whatsapp_number") or config.get("whatsapp") or "").strip()

    if not recipient:
        logger.warning(
            "Notification channel '%s' configured but recipient is empty for client_id=%s",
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
    """
    Create a NotificationDelivery row in pending status.
    Returns None silently if client notification_config is not set up.
    This is intentional — missing config is a setup issue, not a runtime error.
    """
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
        "Notification delivery created: delivery_id=%s channel=%s client_id=%s lead_id=%s",
        delivery.id, channel.value, client.id, lead.id,
    )
    return delivery


# ── Channel senders ────────────────────────────────────────────────────────────

async def _send_email(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    """
    Send lead notification email via Brevo.
    Uses the shared email_service singleton wired with BREVO_API_KEY.
    """
    if "@" not in delivery.recipient:
        raise ValueError(f"Invalid email recipient: {delivery.recipient!r}")

    lead_summary = _build_lead_summary(lead)

    await email_service.send_lead_notification(
        to_email=delivery.recipient,
        lead_summary=lead_summary,
        client_id=delivery.client_id,
    )

    provider_id = f"email-{uuid.uuid4().hex[:12]}"
    return provider_id, 202


def _validate_webhook_url(url: str) -> None:
    """
    Validate webhook URL against SSRF vectors.
    Blocks: non-HTTPS, localhost, private IP ranges, link-local.
    """
    parsed = urlparse(url)

    if parsed.scheme.lower() != "https":
        raise ValueError("Webhook URL must use HTTPS.")

    host = (parsed.hostname or "").lower().strip("[]")  # strip IPv6 brackets

    if not host:
        raise ValueError("Webhook URL has no hostname.")

    if host in _BLOCKED_HOSTS:
        raise ValueError(f"Webhook URL targets a blocked host: {host!r}")

    if any(host.startswith(prefix) for prefix in _BLOCKED_PREFIXES):
        raise ValueError(f"Webhook URL targets a private/reserved IP range: {host!r}")

    # Check numeric IPs — catch 0.0.0.0, 169.254.x.x etc.
    try:
        ip = IPv4Address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError(f"Webhook URL targets a non-public IP: {host!r}")
    except AddressValueError:
        pass  # Not an IPv4 address — try IPv6

    try:
        ip6 = IPv6Address(host)
        if ip6.is_private or ip6.is_loopback or ip6.is_link_local:
            raise ValueError(f"Webhook URL targets a non-public IPv6: {host!r}")
    except AddressValueError:
        pass  # Not an IP at all — domain name, OK


async def _send_webhook(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    """POST lead data to the client's configured webhook URL (HTTPS only)."""
    _validate_webhook_url(delivery.recipient)

    payload = {
        "event": "lead_captured",
        "delivery_id": delivery.id,
        "client_id": delivery.client_id,
        "lead_id": delivery.lead_id,
        "session_id": delivery.session_id,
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
        raise ValueError(
            f"Webhook responded with HTTP {response.status_code}: {response.text[:200]}"
        )

    provider_id = (
        response.headers.get("x-request-id")
        or f"webhook-{uuid.uuid4().hex[:12]}"
    )
    return provider_id, response.status_code


async def _send_whatsapp(delivery: NotificationDelivery, lead: Lead | None) -> tuple[str, int]:
    """Send lead notification via WhatsApp Business API."""
    if not delivery.recipient:
        raise ValueError("WhatsApp recipient phone number is empty.")

    lead_summary = _build_lead_summary(lead)

    message_id = await whatsapp_service.send_text(
        to=delivery.recipient,
        text=lead_summary,
    )
    return message_id or f"wa-{uuid.uuid4().hex[:12]}", 200


# ── Lead summary builder ───────────────────────────────────────────────────────

def _build_lead_summary(lead: Lead | None) -> str:
    """Build a human-readable lead summary for notification messages."""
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


# ── Core send ──────────────────────────────────────────────────────────────────

async def send_delivery(delivery_id: int, db: AsyncSession) -> NotificationDelivery:
    """
    Attempt to send a notification delivery.
    Increments attempt on every call (not just failure).
    Updates status, sent_at, provider_msg_id, http_status, last_error.
    Never raises — terminal failures are recorded and returned.
    """
    delivery = (
        await db.execute(
            select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
        )
    ).scalar_one_or_none()
    if delivery is None:
        raise ValueError(f"Notification delivery not found: {delivery_id}")

    # Guard: already sent or permanently failed
    if delivery.status == NotificationStatus.sent:
        logger.info("Delivery already sent — skipping: delivery_id=%s", delivery_id)
        return delivery

    if delivery.attempt >= _MAX_ATTEMPTS and delivery.status == NotificationStatus.failed:
        logger.warning(
            "Delivery at max attempts — skipping: delivery_id=%s attempt=%d",
            delivery_id, delivery.attempt,
        )
        return delivery

    # Fetch associated lead for payload building
    lead: Lead | None = None
    if delivery.lead_id is not None:
        lead = (
            await db.execute(select(Lead).where(Lead.id == delivery.lead_id))
        ).scalar_one_or_none()

    # Increment attempt at START of send (not just on failure)
    delivery.attempt += 1

    try:
        if delivery.channel == NotificationChannel.email:
            provider_msg_id, http_status = await _send_email(delivery, lead)
        elif delivery.channel == NotificationChannel.webhook:
            provider_msg_id, http_status = await _send_webhook(delivery, lead)
        elif delivery.channel == NotificationChannel.whatsapp:
            provider_msg_id, http_status = await _send_whatsapp(delivery, lead)
        else:
            raise ValueError(f"Unsupported notification channel: {delivery.channel}")

        delivery.status = NotificationStatus.sent
        delivery.sent_at = utcnow()
        delivery.provider_msg_id = provider_msg_id
        delivery.http_status = http_status
        delivery.last_error = None

        logger.info(
            "Notification sent: delivery_id=%s channel=%s recipient=%s attempt=%d",
            delivery_id, delivery.channel.value,
            delivery.recipient[:20], delivery.attempt,
        )

    except Exception as exc:
        delivery.last_error = str(exc)
        delivery.http_status = None

        if delivery.attempt >= _MAX_ATTEMPTS:
            delivery.status = NotificationStatus.failed
            logger.error(
                "Notification permanently failed: delivery_id=%s channel=%s "
                "attempt=%d/%d error=%s",
                delivery_id, delivery.channel.value,
                delivery.attempt, _MAX_ATTEMPTS, exc,
            )
        else:
            delivery.status = NotificationStatus.failed
            logger.warning(
                "Notification attempt failed (retryable): delivery_id=%s "
                "channel=%s attempt=%d/%d error=%s",
                delivery_id, delivery.channel.value,
                delivery.attempt, _MAX_ATTEMPTS, exc,
            )

    await db.flush()
    return delivery


# ── Retry ──────────────────────────────────────────────────────────────────────

async def retry_delivery(delivery_id: int, db: AsyncSession) -> NotificationDelivery:
    """
    Reset a failed delivery and immediately attempt re-send.
    Called by the retry endpoint in notifications.py.
    The router has already validated status and attempt count before calling here.
    """
    delivery = (
        await db.execute(
            select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
        )
    ).scalar_one_or_none()
    if delivery is None:
        raise ValueError(f"Notification delivery not found: {delivery_id}")

    # Reset status to pending before re-send
    delivery.status = NotificationStatus.pending
    delivery.last_error = None
    await db.flush()

    logger.info(
        "Retrying notification delivery: delivery_id=%s channel=%s attempt=%d",
        delivery_id, delivery.channel.value, delivery.attempt,
    )

    # Actually send — don't just reset status and leave it pending
    return await send_delivery(delivery_id=delivery_id, db=db)