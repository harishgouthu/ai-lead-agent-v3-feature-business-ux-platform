from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import verify_hmac_signature
from app.db.models import ChannelEnum, Client
from app.db.session import get_db
from app.services.orchestrator import process_chat_message

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.get("/whatsapp")
async def verify_webhook(hub_mode: str, hub_verify_token: str, hub_challenge: str) -> str:
    """Meta verification handshake (unchanged behavior)."""
    if hub_mode == "subscribe" and hub_verify_token == get_settings().whatsapp_verify_token:
        return hub_challenge
    return "forbidden"


async def _resolve_client_id(db: AsyncSession, value: dict) -> str | None:
    metadata = value.get("metadata", {})
    explicit_client_id = metadata.get("client_id") or value.get("client_id")
    if explicit_client_id:
        exists = (
            await db.execute(
                select(Client.id).where(Client.id == explicit_client_id, Client.is_active.is_(True))
            )
        ).scalar_one_or_none()
        if exists:
            return str(explicit_client_id)

    phone_number_id = metadata.get("phone_number_id")
    display_phone_number = metadata.get("display_phone_number")

    if phone_number_id or display_phone_number:
        clients = (await db.execute(select(Client).where(Client.is_active.is_(True)))).scalars().all()
        for client in clients:
            notification = client.notification_config or {}
            if phone_number_id and notification.get("whatsapp_phone_number_id") == phone_number_id:
                return client.id
            if display_phone_number and notification.get("display_phone_number") == display_phone_number:
                return client.id

    return None


@router.post("/whatsapp")
async def whatsapp_webhook(request: Request, db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    """
    Parse inbound WhatsApp message, call shared chat orchestrator,
    and always return 200 to Meta immediately.
    """
    try:
        raw_payload = await request.body()
        settings = get_settings()
        signature = request.headers.get("X-Hub-Signature-256")

        if not settings.whatsapp_app_secret:
            raise HTTPException(status_code=503, detail="Webhook secret is not configured.")

        if not verify_hmac_signature(raw_payload, signature or "", settings.whatsapp_app_secret):
            raise HTTPException(status_code=401, detail="Invalid webhook signature.")

        payload = await request.json()

        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                client_id = await _resolve_client_id(db, value)
                if not client_id:
                    continue

                client = (
                    await db.execute(
                        select(Client).where(Client.id == client_id, Client.is_active.is_(True))
                    )
                ).scalar_one_or_none()
                if client is None:
                    continue

                for message in value.get("messages", []):
                    body = message.get("text", {}).get("body", "").strip()
                    external_id = message.get("from", "").strip()
                    if not body or not external_id:
                        continue

                    # Shared chat orchestration path; channel fixed to WhatsApp.
                    await process_chat_message(
                        db,
                        client=client,
                        client_id=client_id,
                        message=body,
                        session_external_id=external_id,
                        channel=ChannelEnum.whatsapp,
                    )

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Webhook processing error: {exc}") from exc

    return {"status": "ok"}
