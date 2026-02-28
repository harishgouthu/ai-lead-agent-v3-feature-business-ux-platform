"""Webhook endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from sqlalchemy import select

from app.agents.orchestrator import orchestrate
from app.core.config import get_settings
from app.core.security import verify_hmac_signature
from app.db.models import Client
from app.db.session import AsyncSessionLocal

router = APIRouter()


async def _resolve_client_id(value: dict) -> str:
    metadata = value.get("metadata", {})

    explicit_client_id = metadata.get("client_id") or value.get("client_id")
    if explicit_client_id:
        async with AsyncSessionLocal() as db:
            client = (
                await db.execute(
                    select(Client.id).where(
                        Client.id == explicit_client_id,
                        Client.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if client:
                return explicit_client_id

    phone_number_id = metadata.get("phone_number_id")
    display_phone_number = metadata.get("display_phone_number")

    if phone_number_id or display_phone_number:
        async with AsyncSessionLocal() as db:
            clients = (await db.execute(select(Client).where(Client.is_active.is_(True)))).scalars().all()
            for client in clients:
                notification = client.notification_config or {}
                if notification.get("whatsapp_phone_number_id") == phone_number_id:
                    return client.id
                if notification.get("display_phone_number") == display_phone_number:
                    return client.id

    return ""


async def _process_whatsapp(payload: bytes) -> None:
    """Background process of webhook payload."""
    data = json.loads(payload.decode("utf-8"))
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            client_id = await _resolve_client_id(value)
            for message in value.get("messages", []):
                text = message.get("text", {}).get("body", "")
                phone = message.get("from", "")
                if text and phone and client_id:
                    async with AsyncSessionLocal() as db:
                        await orchestrate(db, client_id, external_id=phone, channel="whatsapp", message=text)


@router.get("/whatsapp")
async def verify_webhook(hub_mode: str, hub_verify_token: str, hub_challenge: str) -> str:
    """Meta webhook verification endpoint."""
    if hub_mode == "subscribe" and hub_verify_token == get_settings().whatsapp_verify_token:
        return hub_challenge
    raise HTTPException(status_code=403, detail="Invalid verify token")


@router.post("/whatsapp")
async def whatsapp_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str = Header(default=""),
) -> dict[str, str]:
    """Validate signature and enqueue async processing."""
    payload = await request.body()
    if not verify_hmac_signature(payload, x_hub_signature_256, get_settings().whatsapp_app_secret):
        raise HTTPException(status_code=403, detail="Invalid signature")
    background_tasks.add_task(_process_whatsapp, payload)
    return {"status": "received"}
