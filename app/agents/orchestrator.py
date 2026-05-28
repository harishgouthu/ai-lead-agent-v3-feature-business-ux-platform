from __future__ import annotations

"""
agents/orchestrator.py new(new) — Conversation Orchestration

Routes each inbound message through the correct flow:
  LEAD flow  — FSM-driven lead capture (name → phone → requirement)
  INFO flow  — RAG retrieval + LLM response generation

Entry points:
  orchestrate()    — primary
  process_chat()   — backward-compatible alias
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intent import classify_intent
from app.agents.lead_fsm import LeadFSM, transition_and_persist
from app.agents.prompts import LEAD_QUESTIONS, RAG_USER_PROMPT_TEMPLATE
from app.db.models import (
    ChannelEnum,
    ChatMessage,
    ChatSession,
    Client,
    LeadCaptureMode,
    MessageRole,
    utcnow,
)
from app.rag.retriever import retrieve_context
from app.services.llm import generate_response, token_count

logger = logging.getLogger(__name__)

_MAX_PROMPT_TOKENS = 6_000
_RAG_TOP_K = 5
_RAG_THRESHOLD = 0.3
_INFO_CONTEXT_LIMIT = 3

LEAD_CHUNK_MARKERS = (
    "may i have your", "please share your", "full name",
    "phone number", "contact number", "callback",
    "call back", "contact me", "lead",
)

INFO_POLICY_MARKERS = (
    "legal", "tax advice", "certified professionals",
    "promotions", "campaign validity", "dynamic and may change",
)

INFO_STOPWORDS = {
    "a", "an", "the", "i", "we", "you", "your", "our",
    "is", "are", "to", "for", "of", "and", "or", "in", "on",
    "hi", "hello", "need", "details", "about",
}


# ── Flow decision ──────────────────────────────────────────────────────────────

def should_enter_lead_flow(
    lead_capture_mode: LeadCaptureMode,
    fsm_state: str,
    intent: str,
) -> bool:
    if lead_capture_mode == LeadCaptureMode.disabled:
        return False
    if fsm_state not in {"IDLE", "CAPTURED"}:
        return True
    if lead_capture_mode == LeadCaptureMode.always:
        return True
    return intent == "LEAD"


# ── Context filtering ──────────────────────────────────────────────────────────

def filter_context_by_intent(intent: str, chunks: list[str]) -> list[str]:
    if intent != "INFO":
        return chunks
    filtered = [c for c in chunks if not any(m in c.lower() for m in LEAD_CHUNK_MARKERS)]
    return filtered or chunks


def _tokens(text: str) -> set[str]:
    return {
        t for raw in text.lower().split()
        if (t := raw.strip(".,!?;:()[]{}\"'`).-_")) and t not in INFO_STOPWORDS
    }


def prioritize_info_context(question: str, chunks: list[str], limit: int = _INFO_CONTEXT_LIMIT) -> list[str]:
    if not chunks:
        return chunks
    q_tokens = _tokens(question)
    if not q_tokens:
        return chunks[:limit]

    scored = []
    for i, chunk in enumerate(chunks):
        overlap = len(q_tokens & _tokens(chunk))
        penalty = -2 if any(m in chunk.lower() for m in INFO_POLICY_MARKERS) else 0
        scored.append((overlap + penalty, -i, chunk))
    scored.sort(reverse=True)

    picked: list[str] = []
    for score, _, chunk in scored:
        if score > 0:
            picked.append(chunk)
        if len(picked) >= limit:
            return picked
    for _, _, chunk in scored:
        if chunk not in picked:
            picked.append(chunk)
        if len(picked) >= limit:
            break
    return picked or chunks[:limit]


# ── DB helpers ─────────────────────────────────────────────────────────────────

def _fsm_state_str(session: ChatSession) -> str:
    """Safely extract FSM state string from session regardless of enum vs str."""
    raw = session.lead_fsm_state
    return raw.value if hasattr(raw, "value") else (raw or "IDLE")


async def _load_active_client(db: AsyncSession, client_id: str) -> Client | None:
    return (
        await db.execute(
            select(Client).where(Client.id == client_id, Client.is_active.is_(True))
        )
    ).scalar_one_or_none()


async def _get_or_create_session(
    db: AsyncSession, client_id: str, external_id: str, channel: str
) -> ChatSession:
    session = (
        await db.execute(
            select(ChatSession).where(
                ChatSession.client_id == client_id,
                ChatSession.external_id == external_id,
                ChatSession.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if session is None:
        session = ChatSession(
            client_id=client_id,
            external_id=external_id,
            channel=ChannelEnum(channel),
        )
        db.add(session)
        await db.flush()
        logger.info(
            "New session created: session_id=%s client_id=%s channel=%s",
            session.id, client_id, channel,
        )

    session.last_active_at = utcnow()
    return session


async def _persist_message(
    db: AsyncSession, session_id: str, role: MessageRole, content: str
) -> None:
    db.add(ChatMessage(session_id=session_id, role=role, content=content))
    await db.flush()


# ── Flow handlers ──────────────────────────────────────────────────────────────

async def _handle_lead_flow(
    db: AsyncSession,
    session: ChatSession,
    client: Client,
    message: str,
    channel: str,
) -> str:
    """Advance FSM one step and return the reply template or completion message."""
    fsm_state = _fsm_state_str(session)
    context = session.context_data or {}

    # Restore full FSM including internal _step from persisted context
    fsm = LeadFSM.from_dict({**context, "fsm_state": fsm_state})

    state, marker, completion_reply = await transition_and_persist(
        fsm=fsm,
        db=db,
        session=session,
        user_input=message,
        client_id=client.id,
        channel=channel,
    )

    logger.info(
        "Lead FSM transition: session_id=%s state=%s marker=%s",
        session.id, state, marker,
    )

    if marker == "complete" and completion_reply:
        return completion_reply

    return LEAD_QUESTIONS.get(marker or "", client.fallback_message or "")


async def _handle_info_flow(client: Client, intent: str, message: str) -> str:
    """Retrieve RAG context and generate LLM response."""
    fallback = client.fallback_message or "I'm sorry, I couldn't find an answer to that."

    context_chunks = await retrieve_context(
        client_id=client.id, query=message, top_k=_RAG_TOP_K, threshold=_RAG_THRESHOLD
    )
    context_chunks = filter_context_by_intent(intent, context_chunks)

    if intent == "INFO":
        context_chunks = prioritize_info_context(message, context_chunks, limit=_INFO_CONTEXT_LIMIT)

    if not context_chunks:
        logger.info("No RAG context: client_id=%s intent=%s", client.id, intent)
        return fallback

    prompt = RAG_USER_PROMPT_TEMPLATE.format(
        intent=intent,
        context="\n".join(context_chunks),
        question=message,
    )

    if token_count(prompt) > _MAX_PROMPT_TOKENS:
        logger.warning(
            "Prompt token overflow: client_id=%s tokens>%d", client.id, _MAX_PROMPT_TOKENS
        )
        return fallback

    return await generate_response(prompt, fallback_message=fallback) or fallback


# ── Main entrypoint ────────────────────────────────────────────────────────────

async def orchestrate(
    db: AsyncSession,
    client_id: str,
    external_id: str,
    channel: str,
    message: str,
) -> str:
    """
    Main orchestration entrypoint. Never raises.

    Steps:
      1. Load client (404 → static error string)
      2. Get/create session, update last_active_at
      3. Persist user message
      4. Classify intent (sync — IntentResult namedtuple)
      5. Route: lead flow or info flow
      6. Persist assistant reply
      7. Return reply
    """
    client = await _load_active_client(db, client_id)
    if client is None:
        logger.warning("orchestrate: client not found: client_id=%s", client_id)
        return "Service unavailable. Please try again later."

    session = await _get_or_create_session(db, client_id, external_id, channel)
    await _persist_message(db, session.id, MessageRole.user, message)

    try:
        # classify_intent is synchronous — returns IntentResult namedtuple
        intent_result = classify_intent(message)
        intent = intent_result.intent

        logger.info(
            "Intent: session_id=%s intent=%s confidence=%.2f runner_up=%s(%.2f)",
            session.id, intent, intent_result.confidence,
            intent_result.runner_up, intent_result.runner_up_score,
        )

        if should_enter_lead_flow(client.lead_capture_mode, _fsm_state_str(session), intent):
            reply = await _handle_lead_flow(
                db=db, session=session, client=client, message=message, channel=channel
            )
        else:
            reply = await _handle_info_flow(client=client, intent=intent, message=message)

    except Exception as exc:
        logger.exception(
            "Orchestration error — fallback: client_id=%s session_id=%s error=%s",
            client_id, session.id, exc,
        )
        reply = client.fallback_message or "Something went wrong. Please try again."

    await _persist_message(db, session.id, MessageRole.assistant, reply)
    return reply


async def process_chat(
    db: AsyncSession,
    client_id: str,
    external_id: str,
    channel: str,
    message: str,
) -> str:
    """Backward-compatible alias for orchestrate()."""
    return await orchestrate(
        db=db, client_id=client_id, external_id=external_id,
        channel=channel, message=message,
    )