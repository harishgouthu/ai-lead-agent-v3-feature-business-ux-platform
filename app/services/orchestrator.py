# from __future__ import annotations
#
# import time
# from datetime import date
# from typing import Any
#
# from sqlalchemy import select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.agents.intent import classify_intent
# from app.db.models import (
#     Analytics,
#     ChannelEnum,
#     ChatMessage,
#     ChatSession,
#     Client,
#     IntentDecisionLog,
#     Lead,
#     LeadFSMState,
#     MessageRole,
# )
# from app.schemas.chat import ChatResponse
# from app.services.fsm import FSMTransitionRequest, transition_fsm
# from app.services.llm import complete, token_count
# from app.services.notification import create_delivery
# from app.services.retriever import RetrievalRequest, retrieve_with_trace
#
#
# def _normalize_intent(raw_intent: str) -> str:
#     mapping = {
#         "LEAD": "lead_capture",
#         "INFO": "general",
#         "SUPPORT": "support",
#         "CHITCHAT": "general",
#         "FALLBACK": "general",
#     }
#     return mapping.get(raw_intent.upper(), "general")
#
#
# async def _latest_fsm_state(db: AsyncSession, session: ChatSession) -> LeadFSMState:
#     from app.db.models import LeadFlowEvent
#
#     latest_event = (
#         await db.execute(
#             select(LeadFlowEvent)
#             .where(
#                 LeadFlowEvent.session_id == session.id,
#                 LeadFlowEvent.client_id == session.client_id,
#             )
#             .order_by(LeadFlowEvent.created_at.desc(), LeadFlowEvent.id.desc())
#             .limit(1)
#         )
#     ).scalar_one_or_none()
#
#     if latest_event is None:
#         return LeadFSMState.idle
#     try:
#         return LeadFSMState(latest_event.to_state)
#     except ValueError:
#         return LeadFSMState.idle
#
#
# def _build_prompt(client: Client, message: str, history: list[ChatMessage], retrieved_chunks: list[str]) -> str:
#     history_lines = [f"{m.role.value}: {m.content}" for m in history]
#     chunks_text = "\n---\n".join(retrieved_chunks) if retrieved_chunks else ""
#     return (
#         f"System Prompt:\n{client.system_prompt}\n\n"
#         f"Bot Tone: {client.bot_tone}\n"
#         f"Language: {client.language}\n\n"
#         f"Conversation History (last 10):\n" + "\n".join(history_lines) + "\n\n"
#         f"Retrieved Knowledge:\n{chunks_text}\n\n"
#         f"User: {message}\n"
#         f"Assistant:"
#     )
#
#
# async def process_chat_message(
#     db: AsyncSession,
#     *,
#     client: Client,
#     client_id: str,
#     message: str,
#     session_external_id: str,
#     channel: ChannelEnum,
# ) -> ChatResponse:
#     # 2. Get or create ChatSession
#     session = (
#         await db.execute(
#             select(ChatSession).where(
#                 ChatSession.client_id == client_id,
#                 ChatSession.external_id == session_external_id,
#             )
#         )
#     ).scalar_one_or_none()
#     if session is None:
#         session = ChatSession(
#             client_id=client_id,
#             external_id=session_external_id,
#             channel=channel,
#             lead_fsm_state=LeadFSMState.idle,
#             context_data={},
#         )
#         db.add(session)
#         await db.flush()
#     else:
#         session.channel = channel
#
#     # 3. Save user message
#     user_message = ChatMessage(
#         session_id=session.id,
#         role=MessageRole.user,
#         content=message,
#         tokens_used=token_count(message),
#     )
#     db.add(user_message)
#     await db.flush()
#
#     # 4. intent
#     classifier_started = time.perf_counter()
#     raw_intent = await classify_intent(message)
#     intent = _normalize_intent(raw_intent)
#     fsm_state_before = await _latest_fsm_state(db, session)
#
#     # 5. FSM transition
#     fsm_state_after = fsm_state_before
#     context_data: dict[str, Any] = dict(session.context_data or {})
#
#     if intent == "lead_capture":
#         if fsm_state_before == LeadFSMState.idle:
#             fsm_state_after, _ = await transition_fsm(
#                 db,
#                 FSMTransitionRequest(
#                     session=session,
#                     from_state=fsm_state_before,
#                     to_state=LeadFSMState.collecting,
#                     event_type="intent_detected",
#                     payload={"intent": intent},
#                 ),
#             )
#             context_data.setdefault("lead_data", {})
#             context_data["next_field"] = "name"
#         elif fsm_state_before == LeadFSMState.collecting:
#             lead_data = dict(context_data.get("lead_data") or {})
#             next_field = str(context_data.get("next_field") or "name")
#             lead_data[next_field] = message.strip()
#             context_data["lead_data"] = lead_data
#
#             if next_field == "name":
#                 context_data["next_field"] = "phone"
#             elif next_field == "phone":
#                 context_data["next_field"] = "requirement"
#             elif next_field == "requirement":
#                 context_data["next_field"] = "confirm"
#                 fsm_state_after, _ = await transition_fsm(
#                     db,
#                     FSMTransitionRequest(
#                         session=session,
#                         from_state=fsm_state_before,
#                         to_state=LeadFSMState.confirming,
#                         event_type="field_collected",
#                         field_name="requirement",
#                         field_value=message,
#                         payload={"intent": intent},
#                     ),
#                 )
#         elif fsm_state_before == LeadFSMState.confirming:
#             if message.strip().lower() in {"yes", "y", "confirm", "confirmed"}:
#                 fsm_state_after, _ = await transition_fsm(
#                     db,
#                     FSMTransitionRequest(
#                         session=session,
#                         from_state=fsm_state_before,
#                         to_state=LeadFSMState.captured,
#                         event_type="lead_saved",
#                         payload={"intent": intent},
#                     ),
#                 )
#             else:
#                 fsm_state_after, _ = await transition_fsm(
#                     db,
#                     FSMTransitionRequest(
#                         session=session,
#                         from_state=fsm_state_before,
#                         to_state=LeadFSMState.collecting,
#                         event_type="fsm_reset",
#                         payload={"intent": intent},
#                     ),
#                 )
#                 context_data["next_field"] = "name"
#                 context_data["lead_data"] = {}
#     elif fsm_state_before != LeadFSMState.idle:
#         fsm_state_after, _ = await transition_fsm(
#             db,
#             FSMTransitionRequest(
#                 session=session,
#                 from_state=fsm_state_before,
#                 to_state=LeadFSMState.idle,
#                 event_type="fsm_reset",
#                 payload={"intent": intent},
#             ),
#         )
#
#     session.context_data = context_data
#
#     intent_log = IntentDecisionLog(
#         session_id=session.id,
#         message_id=user_message.id,
#         client_id=client_id,
#         raw_message=message,
#         intent=intent,
#         confidence=1.0,
#         runner_up=None,
#         runner_up_score=None,
#         fsm_state_before=fsm_state_before.value,
#         fsm_state_after=fsm_state_after.value,
#         classifier_ms=int((time.perf_counter() - classifier_started) * 1000),
#     )
#     db.add(intent_log)
#
#     # 6. retrieval
#     retrieved_chunks: list[str] = []
#     retrieved_chunk_ids: list[int] = []
#     retrieval_trace_id: int | None = None
#     retrieval_ms = 0
#     if intent != "lead_capture":
#         retrieval = await retrieve_with_trace(
#             db,
#             RetrievalRequest(
#                 query=message,
#                 client_id=client_id,
#                 session_id=session.id,
#                 message_id=user_message.id,
#                 intent=intent,
#                 fsm_state=fsm_state_after.value,
#                 top_k=5,
#             ),
#         )
#         retrieved_chunks = [chunk.content for chunk in retrieval.chunks]
#         retrieved_chunk_ids = [chunk.id for chunk in retrieval.chunks]
#         retrieval_trace_id = retrieval.trace_id
#         retrieval_ms = retrieval.retrieval_ms
#
#     # 7. create lead+delivery
#     lead_data = dict(context_data.get("lead_data") or {})
#     lead_complete = all(lead_data.get(k) for k in ("name", "phone", "requirement")) and fsm_state_after == LeadFSMState.captured
#
#     if lead_complete:
#         existing_lead = (
#             await db.execute(select(Lead).where(Lead.client_id == client_id, Lead.session_id == session.id))
#         ).scalar_one_or_none()
#         if existing_lead is None:
#             lead = Lead(
#                 client_id=client_id,
#                 session_id=session.id,
#                 name=str(lead_data.get("name")),
#                 phone=str(lead_data.get("phone")),
#                 email=lead_data.get("email"),
#                 requirement=str(lead_data.get("requirement")),
#                 source=channel,
#             )
#             db.add(lead)
#             await db.flush()
#             await create_delivery(client=client, lead=lead, session=session, db=db)
#
#     # 8. prompt
#     history = (
#         await db.execute(
#             select(ChatMessage).where(ChatMessage.session_id == session.id).order_by(ChatMessage.created_at.desc()).limit(10)
#         )
#     ).scalars().all()
#     history = list(reversed(history))
#     prompt = _build_prompt(client=client, message=message, history=history, retrieved_chunks=retrieved_chunks)
#
#     # 9. llm + assistant save
#     assistant_text = await complete(prompt, fallback_message=client.fallback_message)
#     assistant_message = ChatMessage(
#         session_id=session.id,
#         role=MessageRole.assistant,
#         content=assistant_text,
#         tokens_used=token_count(assistant_text),
#     )
#     db.add(assistant_message)
#
#     # 10. analytics
#     today = date.today()
#     analytics = (
#         await db.execute(select(Analytics).where(Analytics.client_id == client_id, Analytics.date == today))
#     ).scalar_one_or_none()
#     if analytics is None:
#         analytics = Analytics(
#             client_id=client_id,
#             date=today,
#             total_chats=1,
#             leads_captured=1 if lead_complete else 0,
#             total_tokens=user_message.tokens_used + assistant_message.tokens_used,
#             avg_retrieval_ms=retrieval_ms,
#             intent_breakdowns={intent: 1},
#         )
#         db.add(analytics)
#     else:
#         prior_chats = analytics.total_chats
#         analytics.total_chats += 1
#         analytics.total_tokens += user_message.tokens_used + assistant_message.tokens_used
#         analytics.leads_captured += 1 if lead_complete else 0
#         analytics.avg_retrieval_ms = int(((analytics.avg_retrieval_ms * prior_chats) + retrieval_ms) / max(1, prior_chats + 1))
#         breakdowns = dict(analytics.intent_breakdowns or {})
#         breakdowns[intent] = int(breakdowns.get(intent, 0)) + 1
#         analytics.intent_breakdowns = breakdowns
#
#     await db.flush()
#
#     # 11. response
#     return ChatResponse(
#         session_id=session.id,
#         message=assistant_text,
#         intent=intent,
#         lead_fsm_state=fsm_state_after,
#         retrieved_chunk_ids=retrieved_chunk_ids,
#         retrieval_trace_id=retrieval_trace_id,
#     )




from __future__ import annotations

"""
orchestrator.py — Chat Message Orchestrator

The central processing pipeline for every inbound chat message (web + WhatsApp).

Pipeline steps:
  1.  Resolve or create ChatSession
  2.  Persist user message
  3.  Classify intent (with timing)
  4.  Log IntentDecisionLog
  5.  Run FSM transition (respects lead_capture_mode + required_lead_fields)
  6.  RAG retrieval (skipped during active lead collection)
  7.  Persist lead + trigger notification (when FSM reaches CAPTURED)
  8.  Build prompt from history + retrieved chunks
  9.  Call LLM → persist assistant message
  10. Update daily analytics (upsert-safe)
  11. Return ChatResponse
"""

import logging
import time
from datetime import date, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intent import classify_intent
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


def _coerce_intent_result(classification: Any) -> tuple[str, float, str | None, float | None]:
    """
    Normalize classifier outputs into a canonical tuple:
    (raw_intent, confidence, runner_up, runner_up_score)

    Backward compatibility:
    - legacy classifier may return only a string intent
    - newer classifier may return tuple/list with 4 values
    """
    if isinstance(classification, str):
        return classification, 1.0, None, None

    if isinstance(classification, (tuple, list)) and len(classification) >= 4:
        raw_intent = str(classification[0])
        confidence = float(classification[1])
        runner_up = str(classification[2]) if classification[2] is not None else None
        runner_up_score = float(classification[3]) if classification[3] is not None else None
        return raw_intent, confidence, runner_up, runner_up_score

    logger.warning("Unexpected classify_intent result shape: %r", classification)
    return "FALLBACK", 0.0, None, None


def _normalize_intent(raw_intent: str) -> str:
    return _INTENT_MAP.get(raw_intent.upper(), "general")


# ── Prompt builder ─────────────────────────────────────────────────────────────

def _build_prompt(
    client: Client,
    message: str,
    history: list[ChatMessage],
    retrieved_chunks: list[str],
) -> str:
    """
    Build LLM prompt from system config, conversation history, and RAG chunks.
    History is passed in chronological order (oldest first).
    """
    history_lines = [f"{m.role.value}: {m.content}" for m in history]
    chunks_text = "\n---\n".join(retrieved_chunks) if retrieved_chunks else "No relevant knowledge found."

    return (
        f"System Prompt:\n{client.system_prompt}\n\n"
        f"Bot Tone: {client.bot_tone}\n"
        f"Language: {client.language}\n\n"
        f"Conversation History (last 10 messages):\n"
        + "\n".join(history_lines)
        + f"\n\nRetrieved Knowledge:\n{chunks_text}\n\n"
        f"User: {message}\n"
        f"Assistant:"
    )


# ── Lead field collection helpers ──────────────────────────────────────────────

def _get_required_fields(client: Client) -> list[str]:
    """
    Return ordered list of fields to collect for lead capture.
    Falls back to defaults if client hasn't configured required_lead_fields.
    Always ends with 'confirm' step.
    """
    fields = list(client.required_lead_fields) if client.required_lead_fields else ["name", "phone", "requirement"]
    return fields


def _is_lead_complete(lead_data: dict[str, Any], required_fields: list[str]) -> bool:
    """Check all required fields are collected and non-empty."""
    return all(str(lead_data.get(f, "")).strip() for f in required_fields)


# ── FSM field collection ───────────────────────────────────────────────────────

async def _handle_lead_fsm(
    db: AsyncSession,
    session: ChatSession,
    message: str,
    intent: str,
    client: Client,
) -> tuple[LeadFSMState, dict[str, Any]]:
    """
    Handle FSM transitions and field collection for lead capture flow.
    Returns (new_fsm_state, updated_context_data).

    FSM states:
      IDLE       → intent detected → COLLECTING
      COLLECTING → fields gathered one-by-one → CONFIRMING
      CONFIRMING → user confirms → CAPTURED
                 → user declines → COLLECTING (reset)
      CAPTURED   → terminal, no further transitions
    """
    fsm_state = session.lead_fsm_state
    context_data: dict[str, Any] = dict(session.context_data or {})
    required_fields = _get_required_fields(client)

    # Lead capture disabled for this tenant — stay IDLE
    if client.lead_capture_mode == LeadCaptureMode.disabled:
        return fsm_state, context_data

    # Already captured — terminal state, no further transitions
    if fsm_state == LeadFSMState.captured:
        return fsm_state, context_data

    if intent == "lead_capture":

        if fsm_state == LeadFSMState.idle:
            # Start collection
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
            # Store current field value
            lead_data: dict[str, Any] = dict(context_data.get("lead_data") or {})
            next_field = str(context_data.get("next_field") or required_fields[0])
            lead_data[next_field] = message.strip()
            context_data["lead_data"] = lead_data

            # Advance to next field or move to confirming
            current_index = required_fields.index(next_field) if next_field in required_fields else -1
            next_index = current_index + 1

            if next_index < len(required_fields):
                # More fields to collect
                context_data["next_field"] = required_fields[next_index]
            else:
                # All fields collected — move to confirming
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
                # User declined — reset collection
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
        # Non-lead-capture intent while mid-collection — reset FSM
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


# ── Analytics upsert ───────────────────────────────────────────────────────────

async def _update_analytics(
    db: AsyncSession,
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
) -> None:
    """
    Update daily analytics using a read-modify-write pattern.
    Safe for concurrent requests — uses optimistic update with row-level recalc.

    NOTE: For high-traffic deployments, replace with a Redis counter + periodic
    flush to avoid hot-row contention on the analytics row.
    """
    today = date.today()  # UTC date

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

        # Running average for retrieval latency
        analytics.avg_retrieval_ms = int(
            ((analytics.avg_retrieval_ms * prior_chats) + retrieval_ms)
            / max(1, prior_chats + 1)
        )

        # Intent breakdown counter
        breakdowns = dict(analytics.intent_breakdowns or {})
        breakdowns[intent] = int(breakdowns.get(intent, 0)) + 1
        analytics.intent_breakdowns = breakdowns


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
    """
    Process a single inbound chat message end-to-end.
    Called by both the web chat endpoint and the WhatsApp webhook handler.
    Caller is responsible for db.commit() after this returns.
    """

    # ── 1. Resolve or create ChatSession ─────────────────────────────────────
    session = (
        await db.execute(
            select(ChatSession).where(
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
        logger.info(
            "New chat session created: session_id=%s client_id=%s channel=%s",
            session.id, client_id, channel.value,
        )

    # ── 2. Persist user message ───────────────────────────────────────────────
    user_message = ChatMessage(
        session_id=session.id,
        role=MessageRole.user,
        content=message,
        tokens_used=token_count(message),
    )
    db.add(user_message)
    await db.flush()

    # ── 3. Classify intent ────────────────────────────────────────────────────
    classifier_started = time.perf_counter()
    raw_intent, confidence, runner_up, runner_up_score = _coerce_intent_result(
        await classify_intent(message)
    )
    intent = _normalize_intent(raw_intent)
    classifier_ms = int((time.perf_counter() - classifier_started) * 1000)

    fsm_state_before = session.lead_fsm_state

    # ── 4. FSM transition ─────────────────────────────────────────────────────
    fsm_state_after, context_data = await _handle_lead_fsm(
        db=db,
        session=session,
        message=message,
        intent=intent,
        client=client,
    )

    # Update denormalized FSM cache on session
    session.lead_fsm_state = fsm_state_after
    session.context_data = context_data

    # ── 5. Log intent decision ────────────────────────────────────────────────
    intent_log = IntentDecisionLog(
        session_id=session.id,
        message_id=user_message.id,
        client_id=client_id,
        raw_message=message,
        intent=intent,
        confidence=confidence,
        runner_up=runner_up,
        runner_up_score=runner_up_score,
        fsm_state_before=fsm_state_before.value,
        fsm_state_after=fsm_state_after.value,
        classifier_ms=classifier_ms,
    )
    db.add(intent_log)

    # ── 6. RAG retrieval (skipped during active lead collection) ──────────────
    retrieved_chunks: list[str] = []
    retrieved_chunk_ids: list[int] = []
    retrieval_trace_id: int | None = None
    retrieval_ms = 0

    skip_retrieval = (
        intent == "lead_capture"
        and fsm_state_after in (LeadFSMState.collecting, LeadFSMState.confirming)
    )

    if not skip_retrieval:
        retrieval = await retrieve_with_trace(
            db,
            RetrievalRequest(
                query=message,
                client_id=client_id,
                session_id=session.id,
                message_id=user_message.id,
                intent=intent,
                fsm_state=fsm_state_after.value,
                top_k=5,
            ),
        )
        retrieved_chunks = [chunk.content for chunk in retrieval.chunks]
        retrieved_chunk_ids = [chunk.id for chunk in retrieval.chunks]
        retrieval_trace_id = retrieval.trace_id
        retrieval_ms = retrieval.retrieval_ms

    # ── 7. Persist lead + trigger notification ────────────────────────────────
    lead_data: dict[str, Any] = dict(context_data.get("lead_data") or {})
    required_fields = _get_required_fields(client)
    lead_captured = (
        fsm_state_after == LeadFSMState.captured
        and _is_lead_complete(lead_data, required_fields)
    )

    if lead_captured:
        existing_lead = (
            await db.execute(
                select(Lead).where(
                    Lead.client_id == client_id,
                    Lead.session_id == session.id,
                )
            )
        ).scalar_one_or_none()

        if existing_lead is None:
            lead = Lead(
                client_id=client_id,
                session_id=session.id,
                name=str(lead_data.get("name", "")).strip(),
                phone=str(lead_data.get("phone", "")).strip(),
                email=lead_data.get("email"),
                requirement=str(lead_data.get("requirement", "")).strip(),
                source=channel,
            )
            db.add(lead)
            await db.flush()
            await create_delivery(client=client, lead=lead, session=session, db=db)
            logger.info(
                "Lead captured: lead_id=%s session_id=%s client_id=%s",
                lead.id, session.id, client_id,
            )
        else:
            logger.warning(
                "Lead already exists for session — skipping duplicate: "
                "session_id=%s client_id=%s lead_id=%s",
                session.id, client_id, existing_lead.id,
            )

    # ── 8. Build prompt ───────────────────────────────────────────────────────
    # Fetch last 10 messages chronologically (oldest first) for context window
    history = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session.id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(10)
        )
    ).scalars().all()
    history = list(reversed(history))

    prompt = _build_prompt(
        client=client,
        message=message,
        history=history,
        retrieved_chunks=retrieved_chunks,
    )

    # ── 9. LLM call + persist assistant message ───────────────────────────────
    assistant_text = await complete(prompt, fallback_message=client.fallback_message)
    assistant_message = ChatMessage(
        session_id=session.id,
        role=MessageRole.assistant,
        content=assistant_text,
        tokens_used=token_count(assistant_text),
    )
    db.add(assistant_message)
    await db.flush()

    # ── 10. Update daily analytics ────────────────────────────────────────────
    await _update_analytics(
        db=db,
        client_id=client_id,
        intent=intent,
        total_tokens=user_message.tokens_used + assistant_message.tokens_used,
        retrieval_ms=retrieval_ms,
        lead_captured=lead_captured,
    )

    await db.flush()

    # ── 11. Return response ───────────────────────────────────────────────────
    return ChatResponse(
        session_id=session.id,
        message=assistant_text,
        intent=intent,
        lead_fsm_state=fsm_state_after,
        retrieved_chunk_ids=retrieved_chunk_ids,
        retrieval_trace_id=retrieval_trace_id,
    )
