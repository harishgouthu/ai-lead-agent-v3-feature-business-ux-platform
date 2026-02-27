import httpx

from app.core.config import get_settings


async def send_whatsapp_message(to: str, text: str) -> dict:
    settings = get_settings()
    if not settings.whatsapp_api_token or not settings.whatsapp_phone_number_id:
        return {'status': 'skipped'}
    url = f'https://graph.facebook.com/v21.0/{settings.whatsapp_phone_number_id}/messages'
    headers = {'Authorization': f'Bearer {settings.whatsapp_api_token}'}
    payload = {'messaging_product': 'whatsapp', 'to': to, 'type': 'text', 'text': {'body': text}}
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        return resp.json()
