"""Webhook endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request

from app.agents.orchestrator import orchestrate
from app.core.config import get_settings
from app.core.security import verify_hmac_signature
from app.db.session import AsyncSessionLocal

router = APIRouter()


async def _process_whatsapp(payload: bytes) -> None:
    """Background process of webhook payload."""
    data = json.loads(payload.decode("utf-8"))
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for message in value.get("messages", []):
                text = message.get("text", {}).get("body", "")
                phone = message.get("from", "")
                client_id = value.get("metadata", {}).get("display_phone_number", "")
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
