from __future__ import annotations
from typing import Any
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
                connect=5.0,
                read=15.0,
                write=15.0,
                pool=5.0,
            ),
            limits=httpx.Limits(
                max_keepalive_connections=20,
                max_connections=100,
            ),
            http2=False,
        )


    return _http_client



class TelegramServiceError(Exception):
    """Raised when Telegram API fails."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
    ) -> None:

        self.status_code = status_code

        super().__init__(message)


class TelegramService:

    def __init__(
        self,
        bot_token: str,
    ):

        if not bot_token:
            raise TelegramServiceError(
                "Bot token is missing."
            )

        self.bot_token = bot_token

        self.base_url = (
            f"{_TELEGRAM_API_BASE}/bot{bot_token}"
        )

    def _get_url(
        self,
        method: str,
    ) -> str:

        return (
            f"{self.base_url}/{method}"
        )

    async def send_text(
            self,
            chat_id: str,
            text: str,
            parse_mode: str = "HTML",
            suggestions: list[Any] | None = None,
    ) -> int | None:
        """
        Send Telegram text message.

        Returns:
            message_id (int)
        """

        import asyncio
        import time

        # -----------------------------------
        # Validation
        # -----------------------------------

        if not chat_id or not str(chat_id).strip():
            raise TelegramServiceError(
                "chat_id is empty."
            )

        if not text or not text.strip():
            raise TelegramServiceError(
                "Message text is empty."
            )

        # -----------------------------------
        # Telegram max message length
        # -----------------------------------

        if len(text) > 4096:
            logger.warning(
                "telegram_message_truncated",
                extra={
                    "original_length": len(text),
                },
            )

            text = text[:4093] + "..."

        url = self._get_url(
            "sendMessage"
        )

        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
        }

        # -----------------------------------
        # Telegram Reply Keyboard
        # -----------------------------------

        if suggestions:

            keyboard = []

            for suggestion in suggestions:

                if isinstance(
                        suggestion,
                        dict,
                ):

                    button_text = (
                            suggestion.get(
                                "label"
                            )
                            or suggestion.get(
                        "value"
                    )
                            or ""
                    )

                else:

                    button_text = str(
                        suggestion
                    )

                keyboard.append(
                    [
                        {
                            "text": button_text
                        }
                    ]
                )

            payload["reply_markup"] = {
                "keyboard": keyboard,
                "resize_keyboard": True,
                "one_time_keyboard": False,
                "selective": True,
            }

            logger.info(
                "telegram_keyboard_attached",
                extra={
                    "chat_id": chat_id,
                    "suggestions": suggestions,
                },
            )
        client = _get_http_client()

        response = None

        # keep all your existing retry logic below unchanged...

        # -----------------------------------
        # Retry transient failures
        # -----------------------------------

        for attempt in range(3):

            try:

                started = time.perf_counter()

                response = await client.post(
                    url,
                    json=payload,
                    headers={
                        "Connection": "keep-alive",
                    },
                )

                duration_ms = int(
                    (
                        time.perf_counter()
                        - started
                    ) * 1000
                )

                logger.info(
                    "telegram_message_sent",
                    extra={
                        "chat_id": chat_id,
                        "duration_ms": duration_ms,
                        "attempt": attempt + 1,
                    },
                )

                break

            except httpx.TimeoutException as exc:

                logger.warning(
                    "telegram_timeout_retry",
                    extra={
                        "chat_id": chat_id,
                        "attempt": attempt + 1,
                        "error": str(exc),
                    },
                )

                # Final failure
                if attempt == 2:

                    raise TelegramServiceError(
                        f"Telegram API timeout: {exc}"
                    ) from exc

                # Small retry delay
                await asyncio.sleep(
                    1.5 * (attempt + 1)
                )

            except httpx.RequestError as exc:

                logger.warning(
                    "telegram_connection_retry",
                    extra={
                        "chat_id": chat_id,
                        "attempt": attempt + 1,
                        "error": str(exc),
                    },
                )

                # Final failure
                if attempt == 2:

                    raise TelegramServiceError(
                        f"Telegram API connection error: {exc}"
                    ) from exc

                # Small retry delay
                await asyncio.sleep(
                    1.5 * (attempt + 1)
                )

        # -----------------------------------
        # Safety check
        # -----------------------------------

        if response is None:

            raise TelegramServiceError(
                "Telegram API response missing."
            )

        # -----------------------------------
        # HTTP error handling
        # -----------------------------------

        if response.status_code >= 400:

            body = response.text[:300]

            logger.error(
                "telegram_http_error",
                extra={
                    "chat_id": chat_id,
                    "status_code": response.status_code,
                    "body": body,
                },
            )

            raise TelegramServiceError(
                (
                    "Telegram API returned "
                    f"HTTP {response.status_code}: {body}"
                ),
                status_code=response.status_code,
            )

        # -----------------------------------
        # Parse response
        # -----------------------------------

        try:

            data = response.json()

        except Exception as exc:

            logger.exception(
                "telegram_json_parse_failed",
                extra={
                    "chat_id": chat_id,
                },
            )

            raise TelegramServiceError(
                "Invalid Telegram API response."
            ) from exc

        # -----------------------------------
        # Telegram logical error
        # -----------------------------------

        if not data.get("ok"):

            logger.error(
                "telegram_logical_error",
                extra={
                    "chat_id": chat_id,
                    "response": data,
                },
            )

            raise TelegramServiceError(
                f"Telegram API error response: {data}"
            )

        # -----------------------------------
        # Success
        # -----------------------------------

        message_id = (
            data.get("result", {})
            .get("message_id")
        )

        logger.info(
            "telegram_message_success",
            extra={
                "chat_id": chat_id,
                "message_id": message_id,
            },
        )

        return message_id


# ───────────────────────────────────
# Factory (multi-tenant safe)
# ───────────────────────────────────

def get_telegram_service(
    bot_token: str,
) -> TelegramService:

    return TelegramService(
        bot_token
    )



