"""WhatsApp API service."""

from __future__ import annotations

import structlog
import httpx

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


async def send_whatsapp_message(to: str, text: str) -> dict:
    """Send WhatsApp message with graceful API error handling."""
    settings = get_settings()
    if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
        return {"status": "skipped"}

    url = f"https://graph.facebook.com/v21.0/{settings.whatsapp_phone_number_id}/messages"
    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token}"}
    payload = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}}

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPError as exc:
        logger.warning("whatsapp_send_failed", to=to, error=str(exc))
        return {"status": "failed", "error": "whatsapp_error"}
