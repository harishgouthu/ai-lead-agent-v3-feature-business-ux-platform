# from __future__ import annotations
#
# from fastapi import APIRouter, Depends, HTTPException, Query
# from sqlalchemy import func, select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.dependencies import require_owner_or_admin
# from app.db.models import ChatMessage, ChatSession, IntentDecisionLog, LeadFlowEvent, RetrievalTrace, RoleEnum, User
# from app.db.session import get_db
# from app.schemas.chat import ChatMessageListResponse, ChatMessageResponse
# from app.schemas.lead import LeadFlowEventListResponse, LeadFlowEventResponse
# from app.schemas.observability import (
#     IntentDecisionLogListResponse,
#     IntentDecisionLogResponse,
#     RetrievalTraceListResponse,
#     RetrievalTraceResponse,
# )
#
# router = APIRouter(prefix="/sessions", tags=["sessions"])
#
#
# def _enforce_session_scope(user: User, session: ChatSession) -> None:
#     if user.role != RoleEnum.admin and user.client_id != session.client_id:
#         raise HTTPException(status_code=403, detail="Not authorized for this session")
#
#
# @router.get("/{session_id}/messages", response_model=ChatMessageListResponse)
# async def list_session_messages(
#     session_id: str,
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> ChatMessageListResponse:
#     session = (await db.execute(select(ChatSession).where(ChatSession.id == session_id))).scalar_one_or_none()
#     if session is None:
#         raise HTTPException(status_code=404, detail="Session not found")
#
#     _enforce_session_scope(user, session)
#
#     total = (
#         await db.execute(select(func.count(ChatMessage.id)).where(ChatMessage.session_id == session_id))
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(ChatMessage)
#             .where(ChatMessage.session_id == session_id)
#             .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return ChatMessageListResponse(
#         items=[ChatMessageResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )
#
#
# @router.get("/{session_id}/traces", response_model=RetrievalTraceListResponse)
# async def list_session_traces(
#     session_id: str,
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> RetrievalTraceListResponse:
#     session = (
#         await db.execute(select(ChatSession).where(ChatSession.id == session_id))
#     ).scalar_one_or_none()
#     if session is None:
#         raise HTTPException(status_code=404, detail="Session not found")
#
#     _enforce_session_scope(user, session)
#
#     total = (
#         await db.execute(
#             select(func.count(RetrievalTrace.id)).where(
#                 RetrievalTrace.session_id == session_id,
#                 RetrievalTrace.client_id == session.client_id,
#             )
#         )
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(RetrievalTrace)
#             .where(
#                 RetrievalTrace.session_id == session_id,
#                 RetrievalTrace.client_id == session.client_id,
#             )
#             .order_by(RetrievalTrace.created_at.desc(), RetrievalTrace.id.desc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return RetrievalTraceListResponse(
#         items=[RetrievalTraceResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )
#
#
# @router.get("/{session_id}/lead-flow", response_model=LeadFlowEventListResponse)
# async def list_session_lead_flow(
#     session_id: str,
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> LeadFlowEventListResponse:
#     session = (
#         await db.execute(select(ChatSession).where(ChatSession.id == session_id))
#     ).scalar_one_or_none()
#     if session is None:
#         raise HTTPException(status_code=404, detail="Session not found")
#
#     _enforce_session_scope(user, session)
#
#     total = (
#         await db.execute(
#             select(func.count(LeadFlowEvent.id)).where(
#                 LeadFlowEvent.session_id == session_id,
#                 LeadFlowEvent.client_id == session.client_id,
#             )
#         )
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(LeadFlowEvent)
#             .where(
#                 LeadFlowEvent.session_id == session_id,
#                 LeadFlowEvent.client_id == session.client_id,
#             )
#             .order_by(LeadFlowEvent.created_at.asc(), LeadFlowEvent.id.asc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     # `LeadFlowEventResponse` intentionally omits field_value (PII)
#     return LeadFlowEventListResponse(
#         items=[LeadFlowEventResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )
#
#
# @router.get("/{session_id}/intent-decisions", response_model=IntentDecisionLogListResponse)
# async def list_session_intent_decisions(
#     session_id: str,
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> IntentDecisionLogListResponse:
#
#     session = (
#         await db.execute(select(ChatSession).where(ChatSession.id == session_id))
#     ).scalar_one_or_none()
#
#     if session is None:
#         raise HTTPException(status_code=404, detail="Session not found")
#
#     _enforce_session_scope(user, session)
#
#     total = (
#         await db.execute(
#             select(func.count(IntentDecisionLog.id)).where(
#                 IntentDecisionLog.session_id == session_id,
#                 IntentDecisionLog.client_id == session.client_id,
#             )
#         )
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(IntentDecisionLog)
#             .where(
#                 IntentDecisionLog.session_id == session_id,
#                 IntentDecisionLog.client_id == session.client_id,
#             )
#             .order_by(IntentDecisionLog.created_at.asc(), IntentDecisionLog.id.asc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return IntentDecisionLogListResponse(
#         items=[IntentDecisionLogResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )








from __future__ import annotations

"""
sessions.py — Chat Session Observability Router

Read-only endpoints for owners/admins to inspect chat session data.
Used for debugging RAG quality, lead flow, and intent classification.

Endpoints:
  GET /sessions/{session_id}/messages         — Full message history
  GET /sessions/{session_id}/traces           — RAG retrieval traces
  GET /sessions/{session_id}/lead-flow        — FSM state transition history (PII-masked)
  GET /sessions/{session_id}/intent-decisions — Intent classifier decision log

All endpoints:
  - Require owner or admin JWT
  - Scope-check session to the caller's tenant
  - Support pagination (skip/limit)
  - Double-filter on both session_id AND client_id for cross-tenant isolation
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import (
    ChatMessage,
    ChatSession,
    IntentDecisionLog,
    LeadFlowEvent,
    RetrievalTrace,
    RoleEnum,
    User,
)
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


# ── Auth + session fetch helper ────────────────────────────────────────────────

def _enforce_session_scope(user: User, session: ChatSession) -> None:
    """
    Admin can inspect any tenant's sessions.
    Owner can only inspect sessions belonging to their own tenant.
    """
    if user.role == RoleEnum.admin:
        return
    if not user.client_id:
        raise HTTPException(status_code=403, detail="User has no tenant assigned.")
    if user.client_id != session.client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this session.")


async def _get_session_or_404(db: AsyncSession, session_id: str) -> ChatSession:
    """Fetch session by ID, raising 404 if not found."""
    session = (
        await db.execute(select(ChatSession).where(ChatSession.id == session_id))
    ).scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return session


async def _get_authorized_session(
    db: AsyncSession,
    session_id: str,
    user: User,
) -> ChatSession:
    """Fetch session and verify caller is authorized to access it."""
    session = await _get_session_or_404(db, session_id)
    _enforce_session_scope(user, session)
    return session


# ── Messages ───────────────────────────────────────────────────────────────────

@router.get("/{session_id}/messages", response_model=ChatMessageListResponse)
async def list_session_messages(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> ChatMessageListResponse:
    """
    Return the full message history for a session in chronological order.
    Includes user, assistant, and system messages.
    """
    session = await _get_authorized_session(db, session_id, user)

    base_where = [
        ChatMessage.session_id == session_id,
    ]

    total = (
        await db.execute(select(func.count(ChatMessage.id)).where(*base_where))
    ).scalar_one()

    rows = (
        await db.execute(
            select(ChatMessage)
            .where(*base_where)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    logger.debug("Listed %d messages for session_id=%s", len(rows), session_id)

    return ChatMessageListResponse(
        items=[ChatMessageResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


# ── Retrieval traces ───────────────────────────────────────────────────────────

@router.get("/{session_id}/traces", response_model=RetrievalTraceListResponse)
async def list_session_traces(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> RetrievalTraceListResponse:
    """
    Return FAISS/vector retrieval traces for a session.
    Shows query text, filters applied, chunks returned, scores, and latency.
    Used for RAG quality tuning and cross-tenant isolation audits.
    Most recent traces shown first.
    """
    session = await _get_authorized_session(db, session_id, user)

    # Double-filter on session_id + client_id for cross-tenant isolation
    base_where = [
        RetrievalTrace.session_id == session_id,
        RetrievalTrace.client_id == session.client_id,
    ]

    total = (
        await db.execute(select(func.count(RetrievalTrace.id)).where(*base_where))
    ).scalar_one()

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


# ── Lead flow events ───────────────────────────────────────────────────────────

@router.get("/{session_id}/lead-flow", response_model=LeadFlowEventListResponse)
async def list_session_lead_flow(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> LeadFlowEventListResponse:
    """
    Return the FSM state transition history for a session.
    Shows every step: IDLE → COLLECTING → CONFIRMING → CAPTURED.
    field_value is PII-masked at write time (e.g. phone → "****567") — safe to return.
    Ordered chronologically to reconstruct the full conversation flow.
    """
    session = await _get_authorized_session(db, session_id, user)

    base_where = [
        LeadFlowEvent.session_id == session_id,
        LeadFlowEvent.client_id == session.client_id,
    ]

    total = (
        await db.execute(select(func.count(LeadFlowEvent.id)).where(*base_where))
    ).scalar_one()

    rows = (
        await db.execute(
            select(LeadFlowEvent)
            .where(*base_where)
            .order_by(LeadFlowEvent.created_at.asc(), LeadFlowEvent.id.asc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return LeadFlowEventListResponse(
        items=[LeadFlowEventResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


# ── Intent decision log ────────────────────────────────────────────────────────

@router.get("/{session_id}/intent-decisions", response_model=IntentDecisionLogListResponse)
async def list_session_intent_decisions(
    session_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> IntentDecisionLogListResponse:
    """
    Return intent classifier decision log for a session.
    Shows raw message, predicted intent, confidence, runner-up, and FSM state before/after.
    Primary dataset for classifier retraining and quality review.
    Ordered chronologically to match message flow.
    """
    session = await _get_authorized_session(db, session_id, user)

    base_where = [
        IntentDecisionLog.session_id == session_id,
        IntentDecisionLog.client_id == session.client_id,
    ]

    total = (
        await db.execute(select(func.count(IntentDecisionLog.id)).where(*base_where))
    ).scalar_one()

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