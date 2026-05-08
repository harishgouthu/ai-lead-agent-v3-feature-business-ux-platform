from __future__ import annotations

"""
services/telegram.py — Telegram Bot API Service

Production-grade async wrapper for Telegram Bot API.

Features:
  - Connection pooling (shared HTTP client)
  - Proper error handling
  - Multi-tenant safe (token passed per request)
  - Logging + observability
  - Input validation

Usage:
    telegram_service = get_telegram_service(bot_token)

    message_id = await telegram_service.send_text(
        chat_id="123456",
        text="Hello from bot"
    )
"""

import logging
import httpx

logger = logging.getLogger(__name__)

# Telegram API base
_TELEGRAM_API_BASE = "https://api.telegram.org"

# Shared HTTP client (connection reuse like WhatsApp)
_http_client: httpx.AsyncClient | None = None



def _get_http_client() -> httpx.AsyncClient:
    global _http_client

    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=10.0,
                read=30.0,
                write=30.0,
                pool=30.0,
            ),
            limits=httpx.Limits(
                max_connections=100,
                max_keepalive_connections=20,
            ),
        )

    return _http_client



class TelegramServiceError(Exception):
    """Raised when Telegram API fails."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        self.status_code = status_code
        super().__init__(message)


class TelegramService:
    def __init__(self, bot_token: str):
        if not bot_token:
            raise TelegramServiceError("Bot token is missing.")

        self.bot_token = bot_token
        self.base_url = f"{_TELEGRAM_API_BASE}/bot{bot_token}"

    def _get_url(self, method: str) -> str:
        return f"{self.base_url}/{method}"

    async def send_text(
        self,
        chat_id: str,
        text: str,
        parse_mode: str = "HTML",
    ) -> int | None:
        """
        Send Telegram text message.

        Returns:
            message_id (int) if success, else raises exception
        """

        if not chat_id or not str(chat_id).strip():
            raise TelegramServiceError("chat_id is empty.")

        if not text or not text.strip():
            raise TelegramServiceError("Message text is empty.")

        # Telegram limit ~4096 chars
        if len(text) > 4096:
            logger.warning(
                "Telegram message truncated (original=%d chars)",
                len(text),
            )
            text = text[:4093] + "..."

        url = self._get_url("sendMessage")

        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
        }

        try:
            client = _get_http_client()

            response = await client.post(
                url,
                json=payload
            )

        except httpx.TimeoutException as exc:
            logger.error(
                "Telegram API timeout: chat_id=%s error=%s",
                chat_id,
                exc,
            )
            raise TelegramServiceError(
                f"Telegram API timeout: {exc}"
            ) from exc

        except httpx.RequestError as exc:
            logger.error(
                "Telegram API connection error: chat_id=%s error=%s",
                chat_id,
                exc,
            )
            raise TelegramServiceError(
                f"Telegram API connection error: {exc}"
            ) from exc

        if response.status_code >= 400:
            body = response.text[:300]

            logger.error(
                "Telegram API error: chat_id=%s status=%d body=%s",
                chat_id,
                response.status_code,
                body,
            )

            raise TelegramServiceError(
                f"Telegram API returned HTTP {response.status_code}: {body}",
                status_code=response.status_code,
            )

        data = response.json()

        if not data.get("ok"):
            logger.error(
                "Telegram API logical error: chat_id=%s response=%s",
                chat_id,
                data,
            )

            raise TelegramServiceError(
                f"Telegram API error response: {data}"
            )

        message_id = data.get("result", {}).get("message_id")

        logger.info(
            "Telegram message sent: chat_id=%s message_id=%s",
            chat_id,
            message_id,
        )

        return message_id


# ── Factory (multi-tenant safe) ───────────────────────────────────────────────

def get_telegram_service(bot_token: str) -> TelegramService:
    return TelegramService(bot_token)



