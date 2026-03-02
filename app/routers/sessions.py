from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import ChatMessage, ChatSession, IntentDecisionLog, LeadFlowEvent, RetrievalTrace, RoleEnum, User
from app.db.session import get_db
from app.schemas.chat import ChatMessageListResponse, ChatMessageResponse
from app.schemas.lead import LeadFlowEventListResponse, LeadFlowEventResponse
from app.schemas.observability import (
    IntentDecisionLogListResponse,
    IntentDecisionLogResponse,
    RetrievalTraceListResponse,
    RetrievalTraceResponse,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


def _enforce_session_scope(user: User, session: ChatSession) -> None:
    if user.role != RoleEnum.admin and user.client_id != session.client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this session")


@router.get("/{session_id}/messages", response_model=ChatMessageListResponse)
async def list_session_messages(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> ChatMessageListResponse:
    session = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    _enforce_session_scope(user, session)

    total = (
        await db.execute(select(func.count(ChatMessage.id)).where(ChatMessage.session_id == session_id))
    ).scalar_one()

    rows = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return ChatMessageListResponse(
        items=[ChatMessageResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


@router.get("/{session_id}/traces", response_model=RetrievalTraceListResponse)
async def list_session_traces(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> RetrievalTraceListResponse:
    session = (
        await db.execute(select(ChatSession).where(ChatSession.id == session_id))
    ).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    _enforce_session_scope(user, session)

    total = (
        await db.execute(
            select(func.count(RetrievalTrace.id)).where(
                RetrievalTrace.session_id == session_id,
                RetrievalTrace.client_id == session.client_id,
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(RetrievalTrace)
            .where(
                RetrievalTrace.session_id == session_id,
                RetrievalTrace.client_id == session.client_id,
            )
            .order_by(RetrievalTrace.created_at.desc(), RetrievalTrace.id.desc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return RetrievalTraceListResponse(
        items=[RetrievalTraceResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


@router.get("/{session_id}/lead-flow", response_model=LeadFlowEventListResponse)
async def list_session_lead_flow(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> LeadFlowEventListResponse:
    session = (
        await db.execute(select(ChatSession).where(ChatSession.id == session_id))
    ).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    _enforce_session_scope(user, session)

    total = (
        await db.execute(
            select(func.count(LeadFlowEvent.id)).where(
                LeadFlowEvent.session_id == session_id,
                LeadFlowEvent.client_id == session.client_id,
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(LeadFlowEvent)
            .where(
                LeadFlowEvent.session_id == session_id,
                LeadFlowEvent.client_id == session.client_id,
            )
            .order_by(LeadFlowEvent.created_at.asc(), LeadFlowEvent.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    # `LeadFlowEventResponse` intentionally omits field_value (PII)
    return LeadFlowEventListResponse(
        items=[LeadFlowEventResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


@router.get("/{session_id}/messages", response_model=ChatMessageListResponse)
async def list_session_messages(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> ChatMessageListResponse:
    session = (
        await db.execute(select(ChatSession).where(ChatSession.id == session_id))
    ).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    _enforce_session_scope(user, session)

    total = (
        await db.execute(
            select(func.count(ChatMessage.id)).where(ChatMessage.session_id == session_id)
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return ChatMessageListResponse(
        items=[ChatMessageResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )



@router.get("/{session_id}/intent-decisions", response_model=IntentDecisionLogListResponse)
async def list_session_intent_decisions(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> IntentDecisionLogListResponse:

    session = (
        await db.execute(select(ChatSession).where(ChatSession.id == session_id))
    ).scalar_one_or_none()


    session = (
        await db.execute(select(ChatSession).where(ChatSession.id == session_id))
    ).scalar_one_or_none()

    session = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()


    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    _enforce_session_scope(user, session)

    total = (
        await db.execute(
            select(func.count(IntentDecisionLog.id)).where(
                IntentDecisionLog.session_id == session_id,
                IntentDecisionLog.client_id == session.client_id,
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(IntentDecisionLog)
            .where(
                IntentDecisionLog.session_id == session_id,
                IntentDecisionLog.client_id == session.client_id,
            )
            .order_by(IntentDecisionLog.created_at.asc(), IntentDecisionLog.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return IntentDecisionLogListResponse(
        items=[IntentDecisionLogResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )
