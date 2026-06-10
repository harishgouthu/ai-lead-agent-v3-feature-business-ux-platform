# app/routers/telegram_webhook.py(new)

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select


from app.db.session import get_db
from app.db.models import TelegramIntegration, ChannelEnum, Client
from app.services.telegram import get_telegram_service
from app.services.orchestrator import process_chat_message
from app.core.redis_pool import get_redis_pool
from app.core.encryption import decrypt_token

import asyncio

from app.db.session import AsyncSessionLocal


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["telegram"])


async def _process_telegram_message(
    integration_id: int,
    client_id: str,
    text: str,
    chat_id: str,
    token: str,
):
    """
    Background Telegram message processor.

    Runs outside webhook lifecycle so Telegram
    gets immediate ACK response.
    """

    telegram = get_telegram_service(token)

    async with AsyncSessionLocal() as db:

        try:
            # ✅ Fetch fresh client inside new DB session
            client = await db.get(Client, client_id)

            if not client:
                logger.warning(
                    "telegram_client_not_found",
                    extra={
                        "client_id": client_id,
                        "integration_id": integration_id,
                    },
                )
                return

            # ✅ Timeout protection
            logger.warning(
                "TG_PROCESS_START",
                extra={
                    "chat_id": chat_id,
                    "user_message": text,
                    "client_id": client_id,
                },
            )

            response = await asyncio.wait_for(
                process_chat_message(
                    db=db,
                    client=client,
                    client_id=client_id,
                    message=text,
                    session_external_id=chat_id,
                    channel=ChannelEnum.telegram,
                ),
                timeout=25,
            )

            logger.warning(
                "TG_AFTER_PROCESS_CHAT",
                extra={
                    "chat_id": chat_id,
                    "response_message": (
                        response.message[:200]
                        if response and response.message
                        else None
                    ),
                },
            )

            await db.commit()

            logger.warning(
                "TG_DB_COMMIT_SUCCESS",
                extra={
                    "chat_id": chat_id,
                },
            )

            if response and response.message:
                await telegram.send_text(
                    chat_id=chat_id,
                    text=response.message,
                    suggestions=response.suggestions,
                )

                logger.warning(
                    "TG_REPLY_SENT",
                    extra={
                        "chat_id": chat_id,
                    },
                )

        except asyncio.TimeoutError:
            logger.warning( "telegram_message_processing_timeout", extra={ "integration_id": integration_id, "chat_id": chat_id, }, )


        except Exception:

            await db.rollback()

            logger.exception(

                "telegram_message_processing_failed",

                extra={

                    "integration_id": integration_id,

                    "chat_id": chat_id,

                },

            )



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

    if not chat_id or not message_id:
        return {"ok": True}

    if not text:
        text = "[non-text message]"

    # ── Redis duplicate protection ─────────────────────────────────────────
    redis = await get_redis_pool()
    duplicate_key = f"tg_msg:{chat_id}:{message_id}"

    try:
        was_set = await redis.set(duplicate_key, "1", ex=86400, nx=True)
        if not was_set:
            logger.info("Duplicate Telegram message skipped: %s", message_id)
            return {"ok": True}
    except Exception:
        logger.exception("telegram_dedup_failed")

    # ── Resolve tenant (multi-tenant safe) ────────────────────────────────
    try:

        result = await db.execute(
            select(TelegramIntegration).where(
                TelegramIntegration.id == integration_id,
                TelegramIntegration.is_active.is_(True),
            )
        )


        integration = result.scalars().first()

        if not integration:
            logger.warning("Telegram integration not found: %s", integration_id)
            return {"ok": True}

        client = await db.get(Client, integration.client_id)
        if not client:
            logger.warning(
                "telegram_client_not_found",
                extra={
                    "integration_id": integration_id,
                    "client_id": integration.client_id,
                },
            )
            return {"ok": True}

        owner_chat_id = integration.owner_chat_id
        encrypted_token = integration.encrypted_bot_token

        token = decrypt_token(encrypted_token)
        telegram = get_telegram_service(token)

    except Exception:
        logger.exception(
            "telegram_integration_fetch_failed",
            extra={"integration_id": integration_id},
        )
        return {"ok": True}

    # =====================================================
    # 🔥 OWNER CONNECT (/start)
    # =====================================================
    if text.lower() == "/start":
        try:
            if not owner_chat_id:
                integration.owner_chat_id = chat_id
                await db.commit()

                asyncio.create_task(
                    telegram.send_text(
                        chat_id=chat_id,
                        text="✅ Telegram bot connected successfully.",
                    )
                )


                logger.info(
                    "owner_chat_id_set",
                    extra={
                        "integration_id": integration.id,
                        "chat_id": chat_id,
                    },
                )
            else:
                await telegram.send_text(
                    chat_id=chat_id,
                    text="ℹ️ Bot already connected."
                )

        except Exception:
            await db.rollback()
            logger.exception(
                "telegram_start_failed",
                extra={"integration_id": integration_id},
            )

        return {"ok": True}


    background_task = asyncio.create_task(
        _process_telegram_message(
            integration_id=integration_id,
            client_id=client.id,
            text=text,
            chat_id=chat_id,
            token=token,
        )
    )

    background_task.add_done_callback(
        lambda t: logger.exception(
            "telegram_background_task_failed",
            exc_info=t.exception(),
        )
        if t.exception()
        else None
    )

    return {"ok": True}



