from collections import defaultdict
from time import time

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import process_chat
from app.core.config import get_settings
from app.core.dependencies import validate_client_api_key
from app.db.models import Client
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ChatResponse
from app.utils.text import sanitize_text

router = APIRouter()
_rate_window: dict[str, list[float]] = defaultdict(list)


@router.post('/chat/{client_id}', response_model=ChatResponse)
async def chat(client_id: str, payload: ChatRequest, response: Response, db: AsyncSession = Depends(get_db), client: Client = Depends(validate_client_api_key)) -> ChatResponse:
    _ = client
    settings = get_settings()
    now = time()
    window = [t for t in _rate_window[client_id] if now - t <= 60]
    if len(window) >= settings.rate_limit_per_minute:
        response.headers['Retry-After'] = '60'
        raise HTTPException(status_code=429, detail='Rate limit exceeded')
    window.append(now)
    _rate_window[client_id] = window
    clean_message = sanitize_text(payload.message, max_len=1000)
    answer = await process_chat(db, client_id, payload.session_external_id, payload.channel, clean_message)
    return ChatResponse(response=answer)
