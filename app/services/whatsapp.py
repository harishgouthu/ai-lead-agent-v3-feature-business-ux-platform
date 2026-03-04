# """WhatsApp API service."""
#
# from __future__ import annotations
#
# import structlog
# import httpx
#
# from app.core.config import get_settings
#
# logger = structlog.get_logger(__name__)
#
#
# async def send_whatsapp_message(to: str, text: str) -> dict:
#     """Send WhatsApp message with graceful API error handling."""
#     settings = get_settings()
#     if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
#         return {"status": "skipped"}
#
#     url = f"https://graph.facebook.com/v21.0/{settings.whatsapp_phone_number_id}/messages"
#     headers = {"Authorization": f"Bearer {settings.whatsapp_access_token}"}
#     payload = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}}
#
#     try:
#         async with httpx.AsyncClient(timeout=10) as client:
#             resp = await client.post(url, headers=headers, json=payload)
#             resp.raise_for_status()
#             return resp.json()
#     except httpx.HTTPError as exc:
#         logger.warning("whatsapp_send_failed", to=to, error=str(exc))
#         return {"status": "failed", "error": "whatsapp_error"}



from __future__ import annotations

"""
services/whatsapp.py — WhatsApp Business API Service

Wraps Meta WhatsApp Cloud API for outbound message sending.
Used by notification.py to deliver lead alerts via WhatsApp.

Supports:
  - Text messages
  - Template messages (future)

Usage:
    from app.services.whatsapp import whatsapp_service

    message_id = await whatsapp_service.send_text(
        to="+919876543210",
        text="New lead: John Doe, +91...",
    )

Required .env vars:
    WHATSAPP_ACCESS_TOKEN     — Meta Business API token
    WHATSAPP_PHONE_NUMBER_ID  — Sender phone number ID from Meta console
"""

import logging

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Meta WhatsApp Cloud API base URL
_META_API_VERSION = "v21.0"
_META_API_BASE = "https://graph.facebook.com"

# Shared HTTP client — connection pool reused across calls
# Avoids TCP handshake overhead on every notification send
_http_client: httpx.AsyncClient | None = None


def _get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(timeout=10.0)
    return _http_client


class WhatsAppServiceError(Exception):
    """Raised when WhatsApp API returns a non-2xx response."""
    def __init__(self, message: str, status_code: int | None = None) -> None:
        self.status_code = status_code
        super().__init__(message)


class WhatsAppService:
    """
    Async wrapper around Meta WhatsApp Cloud API.
    Singleton accessed via module-level `whatsapp_service`.
    """

    def _get_url(self, phone_number_id: str) -> str:
        return f"{_META_API_BASE}/{_META_API_VERSION}/{phone_number_id}/messages"

    def _get_headers(self, access_token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

    async def send_text(self, to: str, text: str) -> str | None:
        """
        Send a plain text WhatsApp message.

        Args:
            to:   Recipient phone number in E.164 format (e.g. "+919876543210")
            text: Message body (max 4096 chars per Meta spec)

        Returns:
            str  — Meta message ID on success
            None — if WhatsApp not configured (silently skipped)

        Raises:
            WhatsAppServiceError — on API errors (non-2xx response)
        """
        settings = get_settings()

        if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
            logger.info(
                "WhatsApp send skipped — WHATSAPP_ACCESS_TOKEN or "
                "WHATSAPP_PHONE_NUMBER_ID not configured."
            )
            return None

        if not to or not to.strip():
            raise WhatsAppServiceError("Recipient phone number is empty.")

        if not text or not text.strip():
            raise WhatsAppServiceError("Message text is empty.")

        # Truncate to Meta's 4096 char limit
        if len(text) > 4096:
            logger.warning(
                "WhatsApp message truncated to 4096 chars (original=%d chars)", len(text)
            )
            text = text[:4093] + "..."

        url = self._get_url(settings.whatsapp_phone_number_id)
        headers = self._get_headers(settings.whatsapp_access_token)
        payload = {
            "messaging_product": "whatsapp",
            "to": to.strip(),
            "type": "text",
            "text": {"body": text},
        }

        try:
            client = _get_http_client()
            response = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            logger.error("WhatsApp API timeout: to=%s error=%s", to, exc)
            raise WhatsAppServiceError(f"WhatsApp API timeout: {exc}") from exc
        except httpx.RequestError as exc:
            logger.error("WhatsApp API connection error: to=%s error=%s", to, exc)
            raise WhatsAppServiceError(f"WhatsApp API connection error: {exc}") from exc

        if response.status_code >= 400:
            body = response.text[:300]
            logger.error(
                "WhatsApp API error: to=%s status=%d body=%s",
                to, response.status_code, body,
            )
            raise WhatsAppServiceError(
                f"WhatsApp API returned HTTP {response.status_code}: {body}",
                status_code=response.status_code,
            )

        data = response.json()
        message_id = (
            data.get("messages", [{}])[0].get("id")
            if data.get("messages")
            else None
        )

        logger.info(
            "WhatsApp message sent: to=%s message_id=%s",
            to, message_id,
        )
        return message_id

    async def send_template(
        self,
        to: str,
        template_name: str,
        language_code: str = "en_US",
        components: list | None = None,
    ) -> str | None:
        """
        Send a WhatsApp template message.
        Templates must be pre-approved in Meta Business Manager.

        Args:
            to:            Recipient in E.164 format
            template_name: Approved template name
            language_code: Template language (default: en_US)
            components:    Template variable components (optional)

        Returns:
            str  — Meta message ID on success
            None — if WhatsApp not configured
        """
        settings = get_settings()

        if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
            logger.info("WhatsApp template send skipped — not configured.")
            return None

        url = self._get_url(settings.whatsapp_phone_number_id)
        headers = self._get_headers(settings.whatsapp_access_token)
        payload: dict = {
            "messaging_product": "whatsapp",
            "to": to.strip(),
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language_code},
            },
        }
        if components:
            payload["template"]["components"] = components

        try:
            client = _get_http_client()
            response = await client.post(url, headers=headers, json=payload)
        except httpx.RequestError as exc:
            logger.error("WhatsApp template API error: to=%s error=%s", to, exc)
            raise WhatsAppServiceError(f"WhatsApp API error: {exc}") from exc

        if response.status_code >= 400:
            body = response.text[:300]
            logger.error(
                "WhatsApp template API error: to=%s status=%d body=%s",
                to, response.status_code, body,
            )
            raise WhatsAppServiceError(
                f"WhatsApp template API returned HTTP {response.status_code}: {body}",
                status_code=response.status_code,
            )

        data = response.json()
        message_id = (
            data.get("messages", [{}])[0].get("id")
            if data.get("messages")
            else None
        )

        logger.info(
            "WhatsApp template sent: to=%s template=%s message_id=%s",
            to, template_name, message_id,
        )
        return message_id


# ── Singleton ──────────────────────────────────────────────────────────────────

whatsapp_service = WhatsAppService()