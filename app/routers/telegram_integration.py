from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.db.models import TelegramIntegration
from app.core.encryption import encrypt_token
from app.core.config import get_settings

# 🔐 Replace with your auth dependency
# from app.core.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations/telegram", tags=["telegram"])


# ── Helper: Validate Telegram Bot Token ────────────────────────────────────────

async def _validate_telegram_token(token: str) -> dict:
    url = f"https://api.telegram.org/bot{token}/getMe"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url)
    except httpx.RequestError as exc:
        logger.error("Telegram validation request failed: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Telegram API not reachable."
        ) from exc

    if response.status_code != 200:
        logger.error("Telegram validation HTTP error: %s", response.text)
        raise HTTPException(
            status_code=400,
            detail="Invalid Telegram token."
        )

    data = response.json()

    if not data.get("ok"):
        raise HTTPException(
            status_code=400,
            detail="Invalid Telegram bot token."
        )

    return data["result"]


# ── Connect Telegram Bot ───────────────────────────────────────────────────────

@router.post("", status_code=status.HTTP_201_CREATED)
async def connect_telegram_bot(
    payload: dict,
    db: AsyncSession = Depends(get_db),
    # current_user = Depends(get_current_user),
):
    """
    Connect a Telegram bot for a client.

    Flow:
      1. Validate token with Telegram
      2. Encrypt token
      3. Store integration
      4. Set webhook automatically
    """

    token = (payload.get("bot_token") or "").strip()

    if not token:
        raise HTTPException(status_code=400, detail="bot_token is required")

    # 🔹 Step 1: Validate token with Telegram
    bot_info = await _validate_telegram_token(token)

    bot_username = bot_info.get("username")

    if not bot_username:
        raise HTTPException(
            status_code=400,
            detail="Invalid Telegram bot (username missing)."
        )

    # 🔹 Step 2: Prevent duplicates (same bot already connected)
    existing = await db.execute(
        select(TelegramIntegration).where(
            TelegramIntegration.bot_username == bot_username
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail="This Telegram bot is already connected."
        )

    # 🔹 Step 3: Encrypt token
    encrypted_token = encrypt_token(token)

    # 🔹 Step 4: Create integration
    # Replace with real tenant ID
    client_id = payload.get("client_id")  # ⚠️ replace with current_user.client_id

    if not client_id:
        raise HTTPException(status_code=400, detail="client_id is required")

    integration = TelegramIntegration(
        client_id=client_id,
        encrypted_bot_token=encrypted_token,
        bot_username=bot_username,
        is_active=True,
    )

    db.add(integration)
    await db.commit()
    await db.refresh(integration)

    # 🔹 Step 5: Set webhook
    settings = get_settings()

    base_url = settings.app_base_url  # e.g. https://yourdomain.com

    webhook_url = f"{base_url}/webhooks/telegram/{integration.id}"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"https://api.telegram.org/bot{token}/setWebhook",
                params={"url": webhook_url},
            )

        data = response.json()

        if not data.get("ok"):
            logger.error("Failed to set Telegram webhook: %s", data)
            raise HTTPException(
                status_code=500,
                detail="Failed to set Telegram webhook."
            )

    except Exception as exc:
        logger.exception("Telegram webhook setup failed: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Webhook setup failed."
        ) from exc

    logger.info(
        "Telegram bot connected: client_id=%s bot=%s",
        client_id,
        bot_username,
    )

    return {
        "status": "connected",
        "integration_id": integration.id,
        "bot_username": bot_username,
        "webhook_url": webhook_url,
    }