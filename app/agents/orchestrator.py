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

)

INFO_POLICY_MARKERS = (
    "legal",
    "tax advice",
    "certified professionals",
    "promotions",
    "campaign validity",
    "dynamic and may change",
)

INFO_STOPWORDS = {
    "a",
    "an",
    "the",
    "i",
    "we",
    "you",
    "your",
    "our",
    "is",
    "are",
    "to",
    "for",
    "of",
    "and",
    "or",
    "in",
    "on",
    "hi",
    "hello",
    "need",
    "details",
    "about",
}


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


def _tokens(text: str) -> set[str]:
    return {
        token.strip(".,!?;:()[]{}\"'`).-_")
        for token in text.lower().split()
        if token.strip(".,!?;:()[]{}\"'`).-_") and token.strip(".,!?;:()[]{}\"'`).-_") not in INFO_STOPWORDS
    }


def prioritize_info_context(question: str, chunks: list[str], limit: int = 3) -> list[str]:
    """Rank INFO chunks by lexical relevance and down-rank policy/disclaimer text."""
    if not chunks:
        return chunks

    q_tokens = _tokens(question)
    if not q_tokens:
        return chunks[:limit]

    scored: list[tuple[int, int, str]] = []
    for index, chunk in enumerate(chunks):
        c_tokens = _tokens(chunk)
        overlap = len(q_tokens & c_tokens)
        penalty = -2 if any(marker in chunk.lower() for marker in INFO_POLICY_MARKERS) else 0
        scored.append((overlap + penalty, -index, chunk))

    ranked = sorted(scored, reverse=True)
    picked = [chunk for score, _, chunk in ranked if score > 0]
    if len(picked) >= limit:
        return picked[:limit]
    for _, _, chunk in ranked:
        if chunk in picked:
            continue
        picked.append(chunk)
        if len(picked) >= limit:
            break
    return picked or chunks[:limit]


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

            if intent == "INFO":
                context_chunks = prioritize_info_context(message, context_chunks, limit=3)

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
