# from __future__ import annotations
#
# from fastapi import APIRouter, Depends, HTTPException, Request
# from sqlalchemy import select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.config import get_settings
# from app.core.security import verify_hmac_signature
# from app.db.models import ChannelEnum, Client
# from app.db.session import get_db
# from app.services.orchestrator import process_chat_message
#
# router = APIRouter(prefix="/webhooks", tags=["webhooks"])
#
#
# @router.get("/whatsapp")
# async def verify_webhook(hub_mode: str, hub_verify_token: str, hub_challenge: str) -> str:
#     """Meta verification handshake (unchanged behavior)."""
#     if hub_mode == "subscribe" and hub_verify_token == get_settings().whatsapp_verify_token:
#         return hub_challenge
#     return "forbidden"
#
#
# async def _resolve_client_id(db: AsyncSession, value: dict) -> str | None:
#     metadata = value.get("metadata", {})
#     explicit_client_id = metadata.get("client_id") or value.get("client_id")
#     if explicit_client_id:
#         exists = (
#             await db.execute(
#                 select(Client.id).where(Client.id == explicit_client_id, Client.is_active.is_(True))
#             )
#         ).scalar_one_or_none()
#         if exists:
#             return str(explicit_client_id)
#
#     phone_number_id = metadata.get("phone_number_id")
#     display_phone_number = metadata.get("display_phone_number")
#
#     if phone_number_id or display_phone_number:
#         clients = (await db.execute(select(Client).where(Client.is_active.is_(True)))).scalars().all()
#         for client in clients:
#             notification = client.notification_config or {}
#             if phone_number_id and notification.get("whatsapp_phone_number_id") == phone_number_id:
#                 return client.id
#             if display_phone_number and notification.get("display_phone_number") == display_phone_number:
#                 return client.id
#
#     return None
#
#
# @router.post("/whatsapp")
# async def whatsapp_webhook(request: Request, db: AsyncSession = Depends(get_db)) -> dict[str, str]:
#     """
#     Parse inbound WhatsApp message, call shared chat orchestrator,
#     and always return 200 to Meta immediately.
#     """
#     try:
#         raw_payload = await request.body()
#         settings = get_settings()
#         signature = request.headers.get("X-Hub-Signature-256")
#
#         if not settings.whatsapp_app_secret:
#             raise HTTPException(status_code=503, detail="Webhook secret is not configured.")
#
#         if not verify_hmac_signature(raw_payload, signature or "", settings.whatsapp_app_secret):
#             raise HTTPException(status_code=401, detail="Invalid webhook signature.")
#
#         payload = await request.json()
#
#         for entry in payload.get("entry", []):
#             for change in entry.get("changes", []):
#                 value = change.get("value", {})
#                 client_id = await _resolve_client_id(db, value)
#                 if not client_id:
#                     continue
#
#                 client = (
#                     await db.execute(
#                         select(Client).where(Client.id == client_id, Client.is_active.is_(True))
#                     )
#                 ).scalar_one_or_none()
#                 if client is None:
#                     continue
#
#                 for message in value.get("messages", []):
#                     body = message.get("text", {}).get("body", "").strip()
#                     external_id = message.get("from", "").strip()
#                     if not body or not external_id:
#                         continue
#
#                     # Shared chat orchestration path; channel fixed to WhatsApp.
#                     await process_chat_message(
#                         db,
#                         client=client,
#                         client_id=client_id,
#                         message=body,
#                         session_external_id=external_id,
#                         channel=ChannelEnum.whatsapp,
#                     )
#
#     except HTTPException:
#         raise
#     except Exception as exc:
#         raise HTTPException(status_code=400, detail=f"Webhook processing error: {exc}") from exc
#
#     return {"status": "ok"}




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
    """
    Receive and process inbound WhatsApp messages from Meta.

    IMPORTANT: Always returns 200 to Meta regardless of processing outcome.
    Meta retries delivery on any non-200 response, which would cause duplicate
    message processing. Errors are logged for ops visibility instead.

    Processing flow per message:
      1. Verify HMAC signature
      2. Parse payload
      3. Resolve tenant by phone_number_id
      4. Skip duplicate message ids within the same webhook payload
      5. Route to shared chat orchestrator
      6. Commit per message (partial batch success preserved)
    """
    settings = get_settings()

    # ── HMAC verification ─────────────────────────────────────────────────────
    # Must happen before any payload parsing — raw bytes required for signature check.
    if not settings.whatsapp_app_secret:
        logger.error("WHATSAPP_APP_SECRET not configured — rejecting webhook.")
        raise HTTPException(status_code=503, detail="Webhook secret is not configured.")

    raw_body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")

    if not verify_hmac_signature(raw_body, signature, settings.whatsapp_app_secret):
        logger.warning(
            "WhatsApp webhook HMAC verification failed. "
            "IP=%s signature_present=%s",
            request.client.host if request.client else "unknown",
            bool(signature),
        )
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")

    # ── Parse payload ─────────────────────────────────────────────────────────
    # Use raw_body we already have — avoids re-reading the request stream.
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        logger.error("WhatsApp webhook received invalid JSON: %s", exc)
        # Return 200 to prevent Meta retries on malformed payloads we can't fix
        return {"status": "ok"}

    # ── Process entries ───────────────────────────────────────────────────────
    processed = 0
    skipped = 0
    seen_message_ids: set[str] = set()

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})

            client = await _resolve_client(db, value)
            if client is None:
                logger.debug(
                    "WhatsApp webhook: could not resolve client for metadata=%s",
                    value.get("metadata"),
                )
                skipped += 1
                continue

            for message in value.get("messages", []):
                # Only handle text messages for now
                body = message.get("text", {}).get("body", "").strip()
                external_id = message.get("from", "").strip()
                message_id = message.get("id", "")

                if not body or not external_id:
                    logger.debug(
                        "WhatsApp webhook: skipping message with empty body or sender. "
                        "message_id=%s",
                        message_id,
                    )
                    skipped += 1
                    continue

                if _is_duplicate_message_id(message_id, seen_message_ids):
                    logger.info("WhatsApp webhook duplicate skipped: message_id=%s", message_id)
                    skipped += 1
                    continue

                try:
                    await process_chat_message(
                        db,
                        client=client,
                        client_id=client.id,
                        message=body,
                        session_external_id=external_id,
                        channel=ChannelEnum.whatsapp,
                    )
                    # Commit per message — preserves partial batch success
                    await db.commit()
                    processed += 1

                except Exception as exc:
                    # Log and continue — never let one message failure block others
                    await db.rollback()
                    logger.exception(
                        "WhatsApp message processing failed: "
                        "client_id=%s external_id=%s message_id=%s error=%s",
                        client.id,
                        external_id,
                        message_id,
                        exc,
                    )
                    skipped += 1

    logger.info(
        "WhatsApp webhook processed: request_id=%s processed=%d skipped=%d",
        request.headers.get("X-Request-ID"),
        processed,
        skipped,
    )

    # Always 200 — Meta must not retry
    return {"status": "ok"}
