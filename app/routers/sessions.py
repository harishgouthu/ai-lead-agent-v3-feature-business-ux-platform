from __future__ import annotations

"""
sessions.py — Session Observability Router

Endpoints:
  GET /sessions/{session_id}/messages         — Chat transcript
  GET /sessions/{session_id}/traces           — RAG retrieval traces
  GET /sessions/{session_id}/lead-flow        — FSM transition history
  GET /sessions/{session_id}/intent-decisions — Intent classifier decision log
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import ChatMessage, ChatSession, IntentDecisionLog, LeadFlowEvent, RoleEnum, RetrievalTrace, User
from app.db.session import get_db
from app.schemas.chat import ChatMessageListResponse, ChatMessageResponse
from app.schemas.lead import LeadFlowEventListResponse, LeadFlowEventResponse
from app.schemas.observability import (
    IntentDecisionLogListResponse,
    IntentDecisionLogResponse,
    RetrievalTraceListResponse,
    RetrievalTraceResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sessions", tags=["sessions"])


def _enforce_session_scope(user: User, session: ChatSession) -> None:
    """Admin can access any tenant session; owner can access only own tenant."""
    if user.role == RoleEnum.admin:
        return
    if not user.client_id:
        raise HTTPException(status_code=403, detail="User has no tenant assigned.")
    if user.client_id != session.client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this session.")


async def _get_authorized_session(db: AsyncSession, session_id: str, user: User) -> ChatSession:
    session = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    _enforce_session_scope(user, session)
    return session


@router.get("/{session_id}/messages", response_model=ChatMessageListResponse)
async def list_session_messages(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> ChatMessageListResponse:
    await _get_authorized_session(db, session_id, user)

    base_where = [ChatMessage.session_id == session_id]
    total = (await db.execute(select(func.count(ChatMessage.id)).where(*base_where))).scalar_one()
    rows = (
        await db.execute(
            select(ChatMessage)
            .where(*base_where)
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
    session = await _get_authorized_session(db, session_id, user)

    base_where = [
        RetrievalTrace.session_id == session_id,
        RetrievalTrace.client_id == session.client_id,
    ]
    total = (await db.execute(select(func.count(RetrievalTrace.id)).where(*base_where))).scalar_one()
    rows = (
        await db.execute(
            select(RetrievalTrace)
            .where(*base_where)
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
    session = await _get_authorized_session(db, session_id, user)

    base_where = [
        LeadFlowEvent.session_id == session_id,
        LeadFlowEvent.client_id == session.client_id,
    ]
    total = (await db.execute(select(func.count(LeadFlowEvent.id)).where(*base_where))).scalar_one()
    rows = (
        await db.execute(
            select(LeadFlowEvent)
            .where(*base_where)
            .order_by(LeadFlowEvent.created_at.asc(), LeadFlowEvent.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    expose_field_value = user.role == RoleEnum.admin
    items = [
        LeadFlowEventResponse(
            id=row.id,
            session_id=row.session_id,
            client_id=row.client_id,
            lead_id=row.lead_id,
            event_type=row.event_type,
            from_state=row.from_state,
            to_state=row.to_state,
            field_name=row.field_name,
            field_value=row.field_value if expose_field_value else None,
            payload=row.payload,
            created_at=row.created_at,
        )
        for row in rows
    ]

    return LeadFlowEventListResponse(items=items, total=int(total), skip=skip, limit=limit)


@router.get("/{session_id}/intent-decisions", response_model=IntentDecisionLogListResponse)
async def list_session_intent_decisions(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> IntentDecisionLogListResponse:
    session = await _get_authorized_session(db, session_id, user)

    base_where = [
        IntentDecisionLog.session_id == session_id,
        IntentDecisionLog.client_id == session.client_id,
    ]
    total = (await db.execute(select(func.count(IntentDecisionLog.id)).where(*base_where))).scalar_one()
    rows = (
        await db.execute(
            select(IntentDecisionLog)
            .where(*base_where)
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
