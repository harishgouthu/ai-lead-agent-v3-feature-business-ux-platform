"""Conversation orchestration for chat flows."""

from __future__ import annotations

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intent import classify_intent
from app.agents.lead_fsm import LeadFSM
from app.agents.prompts import LEAD_QUESTIONS, RAG_USER_PROMPT_TEMPLATE
from app.db.models import ChannelEnum, ChatMessage, ChatSession, Client, LeadCaptureMode, MessageRole
from app.rag.retriever import retrieve_context
from app.services.llm import generate_response, token_count

logger = structlog.get_logger(__name__)

LEAD_CHUNK_MARKERS = (

    "may i have your",
    "please share your",
    "full name",
    "phone number",
    "contact number",
    "callback",
    "call back",
    "contact me",

    "lead",

)


def should_enter_lead_flow(lead_capture_mode: LeadCaptureMode, fsm_state: str, intent: str) -> bool:
    """Determine whether this turn should use lead-capture FSM."""
    if lead_capture_mode == LeadCaptureMode.disabled:
        return False
    if fsm_state != "IDLE" and fsm_state != "COMPLETE":
        return True
    if lead_capture_mode == LeadCaptureMode.always:
        return True
    return intent == "LEAD"


def filter_context_by_intent(intent: str, chunks: list[str]) -> list[str]:
    """Prevent lead-qualification snippets from overriding info answers."""
    if intent != "INFO":
        return chunks
    filtered: list[str] = []
    for chunk in chunks:
        normalized = chunk.lower()
        if any(marker in normalized for marker in LEAD_CHUNK_MARKERS):
            continue
        filtered.append(chunk)

    # Fail-open: if everything got filtered, keep original context so INFO
    # questions still get answered instead of immediate fallback.
    return filtered or chunks
    return filtered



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

        if should_enter_lead_flow(client.lead_capture_mode, fsm.state, intent):
            state, marker, done_reply = await fsm.transition_and_persist(db, session, message, client_id, channel)
            reply = done_reply if marker == "complete" else LEAD_QUESTIONS.get(state, fallback)
        else:
            context_chunks = await retrieve_context(client_id, message, top_k=5, threshold=0.3)
            context_chunks = filter_context_by_intent(intent, context_chunks)
            if not context_chunks:
                reply = fallback
            else:
                prompt = RAG_USER_PROMPT_TEMPLATE.format(
                    intent=intent,
                    context="\n".join(context_chunks),
                    question=message,
                )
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
