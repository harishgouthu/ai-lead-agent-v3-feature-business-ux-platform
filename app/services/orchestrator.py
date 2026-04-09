from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.util.concurrency import asyncio

from app.services.chat_helpers import acquire_distributed_lock, sanitize_text, release_distributed_lock

"""
orchestrator.py — Chat Message Orchestrator
(unchanged except classify_intent fix — sync call + IntentResult namedtuple support)
"""

import logging
import time
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intent import IntentResult, classify_intent
from app.db.models import (
    Analytics,
    ChannelEnum,
    ChatMessage,
    ChatSession,
    Client,
    IntentDecisionLog,
    Lead,
    LeadCaptureMode,
    LeadFSMState,
    MessageRole,
)
from app.schemas.chat import ChatResponse
from app.services.fsm import FSMTransitionRequest, transition_fsm
from app.services.llm import complete, token_count
from app.services.notification import create_delivery
from app.services.retriever import RetrievalRequest, retrieve_with_trace

logger = logging.getLogger(__name__)

# ── Intent normalization ───────────────────────────────────────────────────────

_INTENT_MAP: dict[str, str] = {
    "LEAD":     "lead_capture",
    "INFO":     "general",
    "SUPPORT":  "support",
    "CHITCHAT": "general",
    "FALLBACK": "general",
}


def _coerce_intent_result(
    classification: Any,
) -> tuple[str, float, str | None, float | None]:
    """
    Normalize classifier output into (raw_intent, confidence, runner_up, runner_up_score).

    Handles:
      - IntentResult namedtuple  (current — agents/intent.py)
      - bare string              (legacy fallback)
      - 4-element tuple/list     (legacy fallback)
    """
    # ── Current: IntentResult namedtuple ──────────────────────────────────────
    if isinstance(classification, IntentResult):
        return (
            classification.intent,
            classification.confidence,
            classification.runner_up,
            classification.runner_up_score,
        )

    # ── Legacy: bare string ───────────────────────────────────────────────────
    if isinstance(classification, str):
        return classification, 1.0, None, None

    # ── Legacy: tuple/list with 4 values ─────────────────────────────────────
    if isinstance(classification, (tuple, list)) and len(classification) >= 4:
        return (
            str(classification[0]),
            float(classification[1]),
            str(classification[2]) if classification[2] is not None else None,
            float(classification[3]) if classification[3] is not None else None,
        )

    logger.warning("Unexpected classify_intent result shape: %r", classification)
    return "FALLBACK", 0.0, None, None


def _normalize_intent(raw_intent: str) -> str:
    return _INTENT_MAP.get(raw_intent.upper(), "general")


def _build_prompt(client, message, history, retrieved_chunks):

    history_lines = [f"{m.role.value}: {m.content}" for m in history]

    chunks_text = "\n\n".join([
        f"[SOURCE {i+1}]\nCONTENT:\n{chunk}"
        for i, chunk in enumerate(retrieved_chunks)
    ]) if retrieved_chunks else "NO_CONTEXT"

    return f"""
            You are a helpful assistant for: {client.name}
            
            ========================
            📚 CONTEXT (USE THIS FIRST)
            ========================
            {chunks_text}
            
            ========================
            📌 INSTRUCTIONS
            ========================
            - Use the provided CONTEXT to answer the question.
            - If relevant information exists, answer clearly using it.
            - If partial information is available, answer as much as possible.
            - Keep answers accurate and concise.
            
            ========================
            ⚠️ IMPORTANT
            ========================
            - Do NOT invent information.
            - Do NOT use unrelated knowledge.
            - Stay grounded in the CONTEXT.
            
            ========================
            ❌ IF NO INFORMATION FOUND
            ========================
            Only if the CONTEXT has NO relevant information, reply:
            "I don’t have that information. Please contact our team."
            
            ========================
            💬 USER QUESTION
            ========================
            {message}
            
            ========================
            🧠 ANSWER
            ========================
            """

# ── Lead field helpers ─────────────────────────────────────────────────────────

def _get_required_fields(client: Client) -> list[str]:
    fields = list(client.required_lead_fields) if client.required_lead_fields else ["name", "phone", "requirement"]
    return fields


def _is_lead_complete(lead_data: dict[str, Any], required_fields: list[str]) -> bool:
    return all(str(lead_data.get(f, "")).strip() for f in required_fields)


# ── FSM handler ────────────────────────────────────────────────────────────────

async def _handle_lead_fsm(
    db: AsyncSession,
    session: ChatSession,
    message: str,
    intent: str,
    client: Client,
) -> tuple[LeadFSMState, dict[str, Any]]:
    fsm_state = session.lead_fsm_state
    context_data: dict[str, Any] = dict(session.context_data or {})
    required_fields = _get_required_fields(client)

    if client.lead_capture_mode == LeadCaptureMode.disabled:
        return fsm_state, context_data

    if fsm_state == LeadFSMState.captured:
        return fsm_state, context_data

    if intent == "lead_capture":
        if fsm_state == LeadFSMState.idle:
            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.idle,
                    to_state=LeadFSMState.collecting,
                    event_type="intent_detected",
                    payload={"intent": intent},
                ),
            )
            context_data.setdefault("lead_data", {})
            context_data["next_field"] = required_fields[0]

        elif fsm_state == LeadFSMState.collecting:
            lead_data: dict[str, Any] = dict(context_data.get("lead_data") or {})
            next_field = str(context_data.get("next_field") or required_fields[0])
            lead_data[next_field] = message.strip()
            context_data["lead_data"] = lead_data

            current_index = required_fields.index(next_field) if next_field in required_fields else -1
            next_index = current_index + 1

            if next_index < len(required_fields):
                context_data["next_field"] = required_fields[next_index]
            else:
                context_data["next_field"] = "confirm"
                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.collecting,
                        to_state=LeadFSMState.confirming,
                        event_type="all_fields_collected",
                        field_name=next_field,
                        field_value=message,
                        payload={"intent": intent, "lead_data_keys": list(lead_data.keys())},
                    ),
                )

        elif fsm_state == LeadFSMState.confirming:
            if message.strip().lower() in {"yes", "y", "confirm", "confirmed", "ok", "sure"}:
                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.confirming,
                        to_state=LeadFSMState.captured,
                        event_type="lead_confirmed",
                        payload={"intent": intent},
                    ),
                )
            else:
                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.confirming,
                        to_state=LeadFSMState.collecting,
                        event_type="lead_declined",
                        payload={"intent": intent},
                    ),
                )
                context_data["next_field"] = required_fields[0]
                context_data["lead_data"] = {}

    elif fsm_state not in (LeadFSMState.idle, LeadFSMState.captured):
        logger.info(
            "FSM reset due to non-lead intent: session_id=%s intent=%s from_state=%s",
            session.id, intent, fsm_state.value,
        )
        fsm_state, _ = await transition_fsm(
            db,
            FSMTransitionRequest(
                session=session,
                from_state=fsm_state,
                to_state=LeadFSMState.idle,
                event_type="fsm_reset",
                payload={"intent": intent},
            ),
        )
        context_data["next_field"] = None
        context_data["lead_data"] = {}

    return fsm_state, context_data


# ── Analytics ──────────────────────────────────────────────────────────────────

async def _update_analytics(
    db: AsyncSession,
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
) -> None:
    today = date.today()

    analytics = (
        await db.execute(
            select(Analytics).where(
                Analytics.client_id == client_id,
                Analytics.date == today,
            )
        )
    ).scalar_one_or_none()

    if analytics is None:
        analytics = Analytics(
            client_id=client_id,
            date=today,
            total_chats=1,
            leads_captured=1 if lead_captured else 0,
            total_tokens=total_tokens,
            avg_retrieval_ms=retrieval_ms,
            intent_breakdowns={intent: 1},
        )
        db.add(analytics)
    else:
        prior_chats = analytics.total_chats
        analytics.total_chats += 1
        analytics.total_tokens += total_tokens
        analytics.leads_captured += 1 if lead_captured else 0
        analytics.avg_retrieval_ms = int(
            ((analytics.avg_retrieval_ms * prior_chats) + retrieval_ms)
            / max(1, prior_chats + 1)
        )
        breakdowns = dict(analytics.intent_breakdowns or {})
        breakdowns[intent] = int(breakdowns.get(intent, 0)) + 1
        analytics.intent_breakdowns = breakdowns

from sqlalchemy.ext.asyncio import AsyncSession
# ── Main orchestrator ──────────────────────────────────────────────────────────
async def process_chat_message(
    db: AsyncSession,
    *,
    client: Client,
    client_id: str,
    message: str,
    session_external_id: str,
    channel: ChannelEnum,
) -> ChatResponse:

    started_global = time.perf_counter()

    pipeline_lock_key = f"chat_pipeline:{client_id}:{session_external_id}"

    try:

        # =====================================================
        # FAANG LEVEL PIPELINE LOCKING
        # =====================================================

        if not await acquire_distributed_lock(pipeline_lock_key, ttl=60):
            raise HTTPException(429, "Pipeline busy. Retry later.")

        async with asyncio.timeout(60):

            # -------------------------------------------------
            # Strong Input Sanitization
            # -------------------------------------------------

            clean_message = sanitize_text(message or "", max_len=4000)

            if not clean_message:
                return ChatResponse(
                    session_id=0,
                    message="",
                    intent="general",
                    lead_fsm_state=LeadFSMState.idle,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                )

            # -------------------------------------------------
            # Session Isolation (Race Safe)
            # -------------------------------------------------

            session = (
                await db.execute(
                    select(ChatSession)
                    .with_for_update()
                    .where(
                        ChatSession.client_id == client_id,
                        ChatSession.external_id == session_external_id,
                    )
                )
            ).scalar_one_or_none()

            if session is None:
                session = ChatSession(
                    client_id=client_id,
                    external_id=session_external_id,
                    channel=channel,
                    lead_fsm_state=LeadFSMState.idle,
                    context_data={},
                )

                db.add(session)
                await db.flush()

            session_id = session.id

            # -------------------------------------------------
            # Persist User Message
            # -------------------------------------------------

            user_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.user,
                content=clean_message,
                tokens_used=token_count(clean_message),
            )

            db.add(user_message)
            await db.flush()

            message_id = user_message.id

            # -------------------------------------------------
            # Intent Classification
            # -------------------------------------------------

            classifier_start = time.perf_counter()

            raw_intent, confidence, runner_up, runner_up_score = _coerce_intent_result(
                classify_intent(clean_message)
            )

            intent = _normalize_intent(raw_intent)

            classifier_ms = int((time.perf_counter() - classifier_start) * 1000)

            # -------------------------------------------------
            # FSM Transition (Atomic Memory Copy)
            # -------------------------------------------------

            fsm_state_before = session.lead_fsm_state
            context_data = dict(session.context_data or {})

            fsm_state_after, context_data = await _handle_lead_fsm(
                db=db,
                session=session,
                message=clean_message,
                intent=intent,
                client=client,
            )

            session.lead_fsm_state = fsm_state_after
            session.context_data = context_data

            await db.flush()

            # -------------------------------------------------
            # Intent Logging
            # -------------------------------------------------

            db.add(
                IntentDecisionLog(
                    session_id=session_id,
                    message_id=message_id,
                    client_id=client_id,
                    raw_message=clean_message,
                    intent=intent,
                    confidence=confidence,
                    runner_up=runner_up,
                    runner_up_score=runner_up_score,
                    fsm_state_before=fsm_state_before.value,
                    fsm_state_after=fsm_state_after.value,
                    classifier_ms=classifier_ms,
                )
            )

            await db.flush()

            # -------------------------------------------------
            # Retrieval Circuit Breaker Layer
            # -------------------------------------------------

            retrieved_chunks = []
            retrieved_chunk_ids = []
            retrieval_trace_id = None
            retrieval_ms = 0

            skip_retrieval = (
                intent == "lead_capture"
                and fsm_state_after in (
                    LeadFSMState.collecting,
                    LeadFSMState.confirming,
                )
            )

            if getattr(client, "embedding_enabled", True) and not skip_retrieval:

                retrieval = await retrieve_with_trace(
                    db,
                    RetrievalRequest(
                        query=clean_message,
                        client_id=client_id,
                        session_id=session_id,
                        message_id=message_id,
                        intent=intent,
                        fsm_state=fsm_state_after.value,
                        top_k=5,
                    ),
                )

                if retrieval and retrieval.chunks:
                    # Deduplicate and filter invalid IDs
                    unique_chunks = {
                        int(c.id): c
                        for c in retrieval.chunks
                        if c is not None and getattr(c, "id", None) not in (None, 0)
                    }.values()

                    retrieved_chunks = [
                        str(c.content).strip()
                        for c in unique_chunks
                        if getattr(c, "content", None)
                    ]

                    retrieved_chunk_ids = [int(c.id) for c in unique_chunks]

                    retrieval_trace_id = retrieval.trace_id
                    retrieval_ms = retrieval.retrieval_ms
            # -------------------------------------------------
            # Lead Capture Protection (No Duplicate Leads)
            # -------------------------------------------------

            lead_data = dict(context_data.get("lead_data") or {})
            required_fields = _get_required_fields(client)

            lead_captured = (
                fsm_state_after == LeadFSMState.captured
                and _is_lead_complete(lead_data, required_fields)
            )

            if lead_captured:

                existing_lead = (
                    await db.execute(
                        select(Lead)
                        .with_for_update()
                        .where(
                            Lead.client_id == client_id,
                            Lead.session_id == session_id,
                        )
                    )
                ).scalar_one_or_none()

                if existing_lead is None:

                    lead = Lead(
                        client_id=client_id,
                        session_id=session_id,
                        name=str(lead_data.get("name", "")).strip(),
                        phone=str(lead_data.get("phone", "")).strip(),
                        email=lead_data.get("email"),
                        requirement=str(lead_data.get("requirement", "")).strip(),
                        source=channel,
                    )

                    db.add(lead)
                    await db.flush()

                    await create_delivery(
                        client=client,
                        lead=lead,
                        session=session,
                        db=db,
                    )

            # -------------------------------------------------
            # Prompt + LLM Execution
            # -------------------------------------------------

            history = (
                await db.execute(
                    select(ChatMessage)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.id.asc())
                    .limit(10)
                )
            ).scalars().all()

            prompt = _build_prompt(
                client=client,
                message=clean_message,
                history=history,
                retrieved_chunks=retrieved_chunks,
            )

            assistant_text = await complete(
                prompt,
                fallback_message=getattr(
                    client,
                    "fallback_message",
                    "Our team will contact you soon."
                ),
            )

            assistant_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.assistant,
                content=assistant_text,
                tokens_used=token_count(assistant_text),
            )

            db.add(assistant_message)
            await db.flush()

            # -------------------------------------------------
            # Analytics Layer
            # -------------------------------------------------

            await _update_analytics(
                db=db,
                client_id=client_id,
                intent=intent,
                total_tokens=user_message.tokens_used +
                assistant_message.tokens_used,
                retrieval_ms=retrieval_ms,
                lead_captured=lead_captured,
            )

            await db.flush()

            return ChatResponse(
                session_id=session_id,
                message=assistant_text,
                intent=intent,
                lead_fsm_state=fsm_state_after,
                retrieved_chunk_ids=retrieved_chunk_ids,
                retrieval_trace_id=retrieval_trace_id,
            )

    except Exception:
        await db.rollback()
        logger.exception("Chat pipeline failed client=%s", client_id)
        raise

    finally:
        await release_distributed_lock(pipeline_lock_key)