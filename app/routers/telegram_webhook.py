# app/routers/telegram_webhook.py

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db.session import get_db
from app.db.models import TelegramIntegration, ChannelEnum
from app.services.telegram import get_telegram_service
from app.services.orchestrator import process_chat_message
from app.core.redis_pool import get_redis_pool
from app.core.encryption import decrypt_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["telegram"])


@router.post("/telegram/{integration_id}")
async def telegram_webhook(
    integration_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    # ── Safe payload parsing ───────────────────────────────────────────────
    try:
        payload = await request.json()
    except Exception:
        logger.error("Invalid Telegram webhook payload")
        return {"ok": True}

    message = payload.get("message") or payload.get("edited_message")

    if not message:
        return {"ok": True}

    text = (message.get("text") or "").strip()
    chat_id = str(message.get("chat", {}).get("id"))
    message_id = message.get("message_id")

    # ✅ Only block if truly invalid
    if not chat_id or not message_id:
        return {"ok": True}

    # ✅ Allow non-text messages
    if not text:
        text = "[non-text message]"

    # ── Redis duplicate protection (CRITICAL) ─────────────────────────────
    redis = await get_redis_pool()

    duplicate_key = f"tg_msg:{chat_id}:{message_id}"

    already_processed = await redis.get(duplicate_key)

    if already_processed:
        logger.info("Duplicate Telegram message skipped: %s", message_id)
        return {"ok": True}

    await redis.set(duplicate_key, "1", ex=86400)

    # ── Resolve tenant (multi-tenant safe) ────────────────────────────────
    result = await db.execute(
        select(TelegramIntegration)
        .options(selectinload(TelegramIntegration.client))
        .where(
            TelegramIntegration.id == integration_id,
            TelegramIntegration.is_active.is_(True),
        )
    )
    integration = result.scalar_one_or_none()

    if not integration:
        logger.warning("Telegram integration not found: %s", integration_id)
        return {"ok": True}

    client = integration.client

    # =====================================================
    # 🔥 OWNER CONNECT (SAFE)
    # =====================================================
    if text.lower() == "/start":
        if not integration.owner_chat_id:
            integration.owner_chat_id = chat_id
            await db.commit()

            decrypted_token = decrypt_token(integration.encrypted_bot_token)
            telegram = get_telegram_service(decrypted_token)

            await telegram.send_text(
                chat_id=chat_id,
                text="✅ Bot connected! You will now receive lead alerts."
            )

            logger.info(
                "owner_chat_id_set",
                extra={
                    "integration_id": integration.id,
                    "chat_id": chat_id,
                },
            )
        else:
            await get_telegram_service(
                decrypt_token(integration.encrypted_bot_token)
            ).send_text(
                chat_id=chat_id,
                text="ℹ️ Bot already connected."
            )

        # 🔴 IMPORTANT: STOP FURTHER PROCESSING
        return {"ok": True}

    # =====================================================
    # 🔥 SET OWNER CHAT ID (FIRST MESSAGE ONLY)
    # ====================================================

    # ── Process message ───────────────────────────────────────────────────
    try:
        response = await process_chat_message(
            db=db,
            client=client,
            client_id=client.id,
            message=text,
            session_external_id=chat_id,
            channel=ChannelEnum.telegram,
        )

        # ── Send reply ────────────────────────────────────────────────────
        if response and response.message:
            try:
                decrypted_token = decrypt_token(
                    integration.encrypted_bot_token
                )

                telegram_service = get_telegram_service(decrypted_token)

                await telegram_service.send_text(
                    chat_id=chat_id,
                    text=response.message,
                )

            except Exception:
                logger.exception(
                    "telegram_reply_send_failed",
                    extra={
                        "chat_id": chat_id,
                        "integration_id": integration_id,
                    },
                )

    except Exception:
        await db.rollback()

        logger.exception(
            "telegram_message_processing_failed",
            extra={"integration_id": integration_id},
        )

    return {"ok": True}