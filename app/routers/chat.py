from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.dependencies import get_current_user, validate_client_api_key
from app.core.security import create_chat_token
from app.db.models import Client, RoleEnum, User
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ChatResponse, ChatTokenRequest, ChatTokenResponse
from app.services.chat_orchestrator import process_chat_message

router = APIRouter(prefix="/chat", tags=["chat"])


import time
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intent import classify_intent
from app.core.config import get_settings
from app.core.dependencies import get_current_user, validate_client_api_key
from app.core.security import create_chat_token
from app.db.models import (
    Analytics,
    ChannelEnum,
    ChatMessage,
    ChatSession,
    Client,
    IntentDecisionLog,
    Lead,
    LeadFSMState,
    MessageRole,
    RoleEnum,
    User,
)
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ChatResponse, ChatTokenRequest, ChatTokenResponse
from app.services.fsm import FSMTransitionRequest, transition_fsm
from app.services.llm import complete, token_count
from app.services.notification import create_delivery
from app.services.retriever import RetrievalRequest, retrieve_with_trace


router = APIRouter(prefix="/chat", tags=["chat"])



def _normalize_intent(raw_intent: str) -> str:
    mapping = {
        "LEAD": "lead_capture",
        "INFO": "general",
        "SUPPORT": "support",
        "CHITCHAT": "general",
        "FALLBACK": "general",
    }
    return mapping.get(raw_intent.upper(), "general")


async def _latest_fsm_state(db: AsyncSession, session: ChatSession) -> LeadFSMState:
    from app.db.models import LeadFlowEvent

    latest_event = (
        await db.execute(
            select(LeadFlowEvent)
            .where(
                LeadFlowEvent.session_id == session.id,
                LeadFlowEvent.client_id == session.client_id,
            )
            .order_by(LeadFlowEvent.created_at.desc(), LeadFlowEvent.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if latest_event is None:
        return LeadFSMState.idle
    try:
        return LeadFSMState(latest_event.to_state)
    except ValueError:
        return LeadFSMState.idle


def _build_prompt(
    client: Client,
    message: str,
    history: list[ChatMessage],
    retrieved_chunks: list[str],
) -> str:
    history_lines = [f"{m.role.value}: {m.content}" for m in history]
    chunks_text = "\n---\n".join(retrieved_chunks) if retrieved_chunks else ""
    return (
        f"System Prompt:\n{client.system_prompt}\n\n"
        f"Bot Tone: {client.bot_tone}\n"
        f"Language: {client.language}\n\n"
        f"Conversation History (last 10):\n" + "\n".join(history_lines) + "\n\n"
        f"Retrieved Knowledge:\n{chunks_text}\n\n"
        f"User: {message}\n"
        f"Assistant:"
    )


@router.post("/{client_id}/token", response_model=ChatTokenResponse)
async def create_public_chat_token(
    client_id: str,
    payload: ChatTokenRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatTokenResponse:
    if current_user.role not in (RoleEnum.admin, RoleEnum.owner):
        raise HTTPException(status_code=403, detail="Owner or admin access required.")

    if current_user.role == RoleEnum.owner and current_user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Owner can only issue token for own tenant.")

    client = (
        await db.execute(select(Client).where(Client.id == client_id, Client.is_active.is_(True)))
    ).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")

    settings = get_settings()
    return ChatTokenResponse(
        chat_token=create_chat_token(client_id=client_id, session_external_id=payload.session_external_id),
        expires_in_seconds=settings.chat_token_expire_minutes * 60,
    )


@router.post("/{client_id}", response_model=ChatResponse)
async def chat(
    client_id: str,
    payload: ChatRequest,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(validate_client_api_key),
) -> ChatResponse:
    # 1. Authenticate via X-Chat-Token or X-API-Key (handled by dependency)
    if client.id != client_id:
        raise HTTPException(status_code=403, detail="Client mismatch in credentials.")

    return await process_chat_message(
        db,
        client=client,
        client_id=client_id,
        message=payload.message,
        session_external_id=payload.session_external_id,
        channel=payload.channel,

    response: Response,
    db: AsyncSession = Depends(get_db),
    client: Client = Depends(validate_client_api_key),
    x_api_key: str | None = Header(default=None),
    x_chat_token: str | None = Header(default=None),
) -> ChatResponse:
    # 1. Authenticate via X-Chat-Token or X-API-Key
    _ = response
    _ = x_api_key
    _ = x_chat_token
    if client.id != client_id:
        raise HTTPException(status_code=403, detail="Client mismatch in credentials.")

    now_ms = time.perf_counter()

    # 2. Get or create ChatSession (scoped to client_id + external_id)
    session = (
        await db.execute(
            select(ChatSession).where(
                ChatSession.client_id == client_id,
                ChatSession.external_id == payload.session_external_id,
            )
        )
    ).scalar_one_or_none()
    if session is None:
        session = ChatSession(
            client_id=client_id,
            external_id=payload.session_external_id,
            channel=payload.channel,
            lead_fsm_state=LeadFSMState.idle,
            context_data={},
        )
        db.add(session)
        await db.flush()

    # 3. Save user ChatMessage → db.flush() to get message.id
    user_message = ChatMessage(
        session_id=session.id,
        role=MessageRole.user,
        content=payload.message,
        tokens_used=token_count(payload.message),
    )
    db.add(user_message)
    await db.flush()

    # 4. Call intent classifier → save IntentDecisionLog row
    classifier_started = time.perf_counter()
    raw_intent = await classify_intent(payload.message)
    intent = _normalize_intent(raw_intent)
    fsm_state_before = await _latest_fsm_state(db, session)

    # 5. Call fsm.transition() → saves LeadFlowEvent, updates session cache
    fsm_state_after = fsm_state_before
    context_data: dict[str, Any] = dict(session.context_data or {})
    event_type = "intent_detected"
    field_name: str | None = None
    field_value: str | None = None

    if intent == "lead_capture":
        if fsm_state_before == LeadFSMState.idle:
            fsm_state_after, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=fsm_state_before,
                    to_state=LeadFSMState.collecting,
                    event_type="intent_detected",
                    payload={"intent": intent},
                ),
            )
            context_data.setdefault("lead_data", {})
            context_data["next_field"] = "name"
        elif fsm_state_before == LeadFSMState.collecting:
            lead_data = dict(context_data.get("lead_data") or {})
            next_field = str(context_data.get("next_field") or "name")
            lead_data[next_field] = payload.message.strip()
            context_data["lead_data"] = lead_data

            if next_field == "name":
                context_data["next_field"] = "phone"
                field_name, field_value = "name", payload.message
            elif next_field == "phone":
                context_data["next_field"] = "requirement"
                field_name, field_value = "phone", payload.message
            elif next_field == "requirement":
                context_data["next_field"] = "confirm"
                field_name, field_value = "requirement", payload.message
                fsm_state_after, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=fsm_state_before,
                        to_state=LeadFSMState.confirming,
                        event_type="field_collected",
                        field_name=field_name,
                        field_value=field_value,
                        payload={"intent": intent},
                    ),
                )
        elif fsm_state_before == LeadFSMState.confirming:
            if payload.message.strip().lower() in {"yes", "y", "confirm", "confirmed"}:
                fsm_state_after, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=fsm_state_before,
                        to_state=LeadFSMState.captured,
                        event_type="lead_saved",
                        payload={"intent": intent},
                    ),
                )
            else:
                fsm_state_after, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=fsm_state_before,
                        to_state=LeadFSMState.collecting,
                        event_type="fsm_reset",
                        payload={"intent": intent},
                    ),
                )
                context_data["next_field"] = "name"
                context_data["lead_data"] = {}
    elif fsm_state_before != LeadFSMState.idle:
        fsm_state_after, _ = await transition_fsm(
            db,
            FSMTransitionRequest(
                session=session,
                from_state=fsm_state_before,
                to_state=LeadFSMState.idle,
                event_type="fsm_reset",
                payload={"intent": intent},
            ),
        )

    session.context_data = context_data

    intent_log = IntentDecisionLog(
        session_id=session.id,
        message_id=user_message.id,
        client_id=client_id,
        raw_message=payload.message,
        intent=intent,
        confidence=1.0,
        runner_up=None,
        runner_up_score=None,
        fsm_state_before=fsm_state_before.value,
        fsm_state_after=fsm_state_after.value,
        classifier_ms=int((time.perf_counter() - classifier_started) * 1000),
    )
    db.add(intent_log)

    # 6. If intent != "lead_capture": call retriever → saves RetrievalTrace
    retrieved_chunks: list[str] = []
    retrieved_chunk_ids: list[int] = []
    retrieval_trace_id: int | None = None
    retrieval_ms = 0
    if intent != "lead_capture":
        retrieval = await retrieve_with_trace(
            db,
            RetrievalRequest(
                query=payload.message,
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

    # 7. If lead data complete after FSM: create Lead row, create_delivery()
    lead_data = dict(context_data.get("lead_data") or {})
    lead_complete = all(lead_data.get(k) for k in ("name", "phone", "requirement")) and fsm_state_after == LeadFSMState.captured

    if lead_complete:
        existing_lead = (
            await db.execute(
                select(Lead).where(Lead.client_id == client_id, Lead.session_id == session.id)
            )
        ).scalar_one_or_none()
        if existing_lead is None:
            lead = Lead(
                client_id=client_id,
                session_id=session.id,
                name=str(lead_data.get("name")),
                phone=str(lead_data.get("phone")),
                email=lead_data.get("email"),
                requirement=str(lead_data.get("requirement")),
                source=ChannelEnum.whatsapp if payload.channel == ChannelEnum.whatsapp else ChannelEnum.web,
            )
            db.add(lead)
            await db.flush()
            await create_delivery(client=client, lead=lead, session=session, db=db)

    # 8. Build LLM prompt using retrieved chunks + last 10 messages history
    history = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session.id)
            .order_by(ChatMessage.created_at.desc())
            .limit(10)
        )
    ).scalars().all()
    history = list(reversed(history))

    prompt = _build_prompt(
        client=client,
        message=payload.message,
        history=history,
        retrieved_chunks=retrieved_chunks,
    )

    # 9. Call LLM → save assistant ChatMessage with tokens_used
    assistant_text = await complete(prompt, fallback_message=client.fallback_message)
    assistant_message = ChatMessage(
        session_id=session.id,
        role=MessageRole.assistant,
        content=assistant_text,
        tokens_used=token_count(assistant_text),
    )
    db.add(assistant_message)

    # 10. Upsert Analytics row (increment total_chats, total_tokens, avg_retrieval_ms)
    today = date.today()
    analytics = (
        await db.execute(
            select(Analytics).where(Analytics.client_id == client_id, Analytics.date == today)
        )
    ).scalar_one_or_none()

    if analytics is None:
        analytics = Analytics(
            client_id=client_id,
            date=today,
            total_chats=1,
            leads_captured=1 if lead_complete else 0,
            total_tokens=user_message.tokens_used + assistant_message.tokens_used,
            avg_retrieval_ms=retrieval_ms,
            intent_breakdowns={intent: 1},
        )
        db.add(analytics)
    else:
        prior_chats = analytics.total_chats
        analytics.total_chats += 1
        analytics.total_tokens += user_message.tokens_used + assistant_message.tokens_used
        analytics.leads_captured += 1 if lead_complete else 0
        analytics.avg_retrieval_ms = int(
            ((analytics.avg_retrieval_ms * prior_chats) + retrieval_ms) / max(1, prior_chats + 1)
        )
        breakdowns = dict(analytics.intent_breakdowns or {})
        breakdowns[intent] = int(breakdowns.get(intent, 0)) + 1
        analytics.intent_breakdowns = breakdowns

    # 11. db.commit()
    await db.commit()

    # 12. Return assistant message text
    return ChatResponse(
        session_id=session.id,
        message=assistant_text,
        intent=intent,
        lead_fsm_state=fsm_state_after,
        retrieved_chunk_ids=retrieved_chunk_ids,
        retrieval_trace_id=retrieval_trace_id,


    )
