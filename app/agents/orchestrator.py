"""Conversation orchestration for chat flows."""

from __future__ import annotations

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intent import classify_intent
from app.agents.lead_fsm import LeadFSM
from app.agents.prompts import LEAD_QUESTIONS, RAG_USER_PROMPT_TEMPLATE
from app.rag.retriever import retrieve_context
from app.db.models import ChannelEnum, ChatMessage, ChatSession, Client, MessageRole
from app.services.llm import generate_response, token_count

logger = structlog.get_logger(__name__)


async def get_or_create_session(
    db: AsyncSession,
    client_id: str,
    external_id: str,
    channel: str,
) -> ChatSession:
    """Load session by external ID or create a new one."""
    result = await db.execute(
        select(ChatSession).where(
            ChatSession.client_id == client_id,
            ChatSession.external_id == external_id,
        )
    )
    session = result.scalar_one_or_none()
    if session is None:
        session = ChatSession(client_id=client_id, external_id=external_id, channel=ChannelEnum(channel))
        db.add(session)
        await db.flush()
    return session


async def orchestrate(
    db: AsyncSession,
    client_id: str,
    external_id: str,
    channel: str,
    message: str,
) -> str:
    """Main orchestration entrypoint."""
    client = (
        await db.execute(select(Client).where(Client.id == client_id, Client.is_active.is_(True)))
    ).scalar_one_or_none()
    if client is None:
        return "Client not found"

    fallback = client.fallback_message
    session = await get_or_create_session(db, client_id, external_id, channel)
    db.add(ChatMessage(session_id=session.id, role=MessageRole.user, content=message))

    try:
        intent = await classify_intent(message)
        fsm = LeadFSM(state=session.lead_fsm_state, data=session.context_data or {})

        if fsm.state != "COMPLETE" and (fsm.state != "IDLE" or intent == "LEAD"):
            state, marker, done_reply = await fsm.transition_and_persist(db, session, message, client_id, channel)
            reply = done_reply if marker == "complete" else LEAD_QUESTIONS.get(state, fallback)
        else:
            context_chunks = await retrieve_context(client_id, message, top_k=5, threshold=0.3)
            if not context_chunks:
                reply = fallback
            else:
                prompt = RAG_USER_PROMPT_TEMPLATE.format(context="\n".join(context_chunks), question=message)
                if token_count(prompt) > 6000:
                    reply = fallback
                else:
                    llm_response = await generate_response(prompt, fallback_message=fallback)
                    reply = llm_response or fallback
    except Exception:
        logger.exception("orchestration_failed", client_id=client_id, session_id=session.id)
        reply = fallback

    db.add(ChatMessage(session_id=session.id, role=MessageRole.assistant, content=reply))
    await db.commit()
    return reply


async def process_chat(
    db: AsyncSession,
    client_id: str,
    external_id: str,
    channel: str,
    message: str,
) -> str:
    """Backward-compatible wrapper."""
    return await orchestrate(db, client_id, external_id, channel, message)
