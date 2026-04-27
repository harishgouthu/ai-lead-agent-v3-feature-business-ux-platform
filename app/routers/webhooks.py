




from __future__ import annotations

"""
webhooks.py — WhatsApp Webhook Router

Handles Meta WhatsApp Business API integration.

Endpoints:
  GET  /webhooks/whatsapp — Meta verification handshake (one-time setup)
  POST /webhooks/whatsapp — Inbound message handler

Security:
  Every inbound POST is verified via HMAC-SHA256 signature before processing.
  Invalid signatures are rejected with 401 before any DB access.

Design:
  - Always returns 200 to Meta immediately (Meta retries on non-200)
  - Errors are logged but don't surface to Meta (prevent retry storms)
  - Client resolved by phone_number_id stored in notification_config
  - Shares the same process_chat_message orchestrator as the web chat endpoint
  - db.commit() called per message so partial batch success is preserved
"""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import verify_hmac_signature
from app.db.models import ChannelEnum, Client
from app.db.session import get_db
from app.services.orchestrator import process_chat_message
from app.services.whatsapp import whatsapp_service
from app.core.redis_pool import get_redis_pool
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


# ── Meta verification handshake ────────────────────────────────────────────────

@router.get("/whatsapp")
async def verify_webhook(
    hub_mode: str,
    hub_verify_token: str,
    hub_challenge: str,
) -> Response:
    """
    One-time Meta webhook verification handshake.
    Meta sends this GET when you register the webhook URL in the developer console.
    Must echo back hub_challenge with 200, or return 403 to reject.
    """
    settings = get_settings()

    if hub_mode == "subscribe" and hub_verify_token == settings.whatsapp_verify_token:
        logger.info("WhatsApp webhook verified successfully.")
        return Response(content=hub_challenge, media_type="text/plain")

    logger.warning(
        "WhatsApp webhook verification failed: mode=%s token_match=%s",
        hub_mode,
        hub_verify_token == settings.whatsapp_verify_token,
    )
    raise HTTPException(status_code=403, detail="Webhook verification failed.")


# ── Client resolution ──────────────────────────────────────────────────────────

async def _resolve_client(db: AsyncSession, value: dict) -> Client | None:
    """
    Resolve which tenant owns this inbound WhatsApp message.

    Resolution order:
      1. Explicit client_id in metadata (set by advanced integrations)
      2. Match phone_number_id from notification_config
      3. Match display_phone_number from notification_config

    Step 2/3 uses direct lookup against JSON fields in clients.notification_config.
    An expression index is added in Alembic to keep this O(1)-like lookup behavior.
    """
    metadata = value.get("metadata", {})

    # ── 1. Explicit client_id ─────────────────────────────────────────────────
    explicit_client_id = metadata.get("client_id") or value.get("client_id")
    if explicit_client_id:
        client = (
            await db.execute(
                select(Client).where(
                    Client.id == explicit_client_id,
                    Client.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if client:
            return client

    # ── 2 & 3. Match by phone identifiers via indexed JSON expression lookup ─
    phone_number_id = metadata.get("phone_number_id")
    display_phone_number = metadata.get("display_phone_number")

    if not phone_number_id and not display_phone_number:
        return None

    if phone_number_id:
        client = (
            await db.execute(
                select(Client).where(
                    Client.is_active.is_(True),
                    Client.notification_config["whatsapp_phone_number_id"].as_string() == phone_number_id,
                )
            )
        ).scalar_one_or_none()
        if client:
            return client

    if display_phone_number:
        client = (
            await db.execute(
                select(Client).where(
                    Client.is_active.is_(True),
                    Client.notification_config["display_phone_number"].as_string() == display_phone_number,
                )
            )
        ).scalar_one_or_none()
        if client:
            return client

    return None


def _is_duplicate_message_id(message_id: str, seen_message_ids: set[str]) -> bool:
    normalized = message_id.strip()
    if not normalized:
        return False
    if normalized in seen_message_ids:
        return True
    seen_message_ids.add(normalized)
    return False


# ── Inbound message handler ────────────────────────────────────────────────────

@router.post("/whatsapp", status_code=status.HTTP_200_OK)
async def whatsapp_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:

    settings = get_settings()

    if not settings.whatsapp_app_secret:
        logger.error("WHATSAPP_APP_SECRET not configured")
        raise HTTPException(
            status_code=503,
            detail="Webhook secret is not configured."
        )

    raw_body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")

    if not verify_hmac_signature(
        raw_body,
        signature,
        settings.whatsapp_app_secret
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook signature."
        )

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        logger.error("Invalid WhatsApp webhook payload")
        return {"status": "ok"}

    processed = 0
    skipped = 0

    # ✅ global redis reuse
    redis = await get_redis_pool()

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):

            value = change.get("value", {})

            # Optional: ignore delivery/read statuses
            if value.get("statuses"):
                continue

            client = await _resolve_client(db, value)

            if client is None:
                skipped += 1
                continue

            for message in value.get("messages", []):

                body = message.get("text", {}).get("body", "").strip()
                external_id = message.get("from", "").strip()
                message_id = message.get("id", "").strip()

                if not body or not external_id:
                    skipped += 1
                    continue

                # ✅ Redis duplicate prevention
                duplicate_key = f"wa_msg:{message_id}"

                already_processed = await redis.get(duplicate_key)

                if already_processed:
                    logger.info(
                        "Duplicate WhatsApp message skipped: %s",
                        message_id
                    )
                    skipped += 1
                    continue

                await redis.set(
                    duplicate_key,
                    "1",
                    ex=86400
                )

                try:
                    response = await process_chat_message(
                        db=db,
                        client=client,
                        client_id=client.id,
                        message=body,
                        session_external_id=external_id,
                        channel=ChannelEnum.whatsapp,
                    )

                    if response and response.message:
                        try:
                            await whatsapp_service.send_text(
                                to=external_id,
                                text=response.message
                            )
                        except Exception as wa_exc:
                            logger.exception(
                                "whatsapp_reply_send_failed: %s",
                                wa_exc
                            )

                    processed += 1

                except Exception as exc:
                    await db.rollback()

                    logger.exception(
                        "whatsapp_message_processing_failed: %s",
                        exc
                    )

                    skipped += 1

    logger.info(
        "WhatsApp webhook processed processed=%s skipped=%s",
        processed,
        skipped
    )

    return {"status": "ok"}