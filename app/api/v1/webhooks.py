from fastapi import APIRouter, Header, HTTPException, Request

from app.core.config import get_settings
from app.core.security import verify_hmac_signature

router = APIRouter()


@router.get('/whatsapp')
async def verify_webhook(hub_mode: str, hub_verify_token: str, hub_challenge: str) -> str:
    if hub_mode == 'subscribe' and hub_verify_token == get_settings().whatsapp_verify_token:
        return hub_challenge
    raise HTTPException(status_code=403, detail='Invalid verify token')


@router.post('/whatsapp')
async def whatsapp_webhook(request: Request, x_hub_signature_256: str = Header(default='')) -> dict[str, str]:
    payload = await request.body()
    if not verify_hmac_signature(payload, x_hub_signature_256, get_settings().whatsapp_app_secret):
        raise HTTPException(status_code=403, detail='Invalid signature')
    return {'status': 'received'}
