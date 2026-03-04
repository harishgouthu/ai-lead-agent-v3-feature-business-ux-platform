# from __future__ import annotations
#
# from datetime import date, datetime, timedelta, timezone
#
# from fastapi import APIRouter, Depends, HTTPException, Query
# from sqlalchemy import Date, cast, func, select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.dependencies import require_owner_or_admin
# from app.db.models import Analytics, IntentDecisionLog, RoleEnum, User
# from app.db.session import get_db
# from app.schemas.analytics import (
#     AnalyticsListResponse,
#     AnalyticsResponse,
#     IntentBreakdownListResponse,
#     IntentBreakdownResponse,
# )
#
# router = APIRouter(prefix="/analytics", tags=["analytics"])
#
#
# def _enforce_client_scope(user: User, client_id: str) -> None:
#     if user.role != RoleEnum.admin and user.client_id != client_id:
#         raise HTTPException(status_code=403, detail="Not authorized for this client")
#
#
# @router.get("/{client_id}", response_model=AnalyticsListResponse)
# async def list_daily_analytics(
#     client_id: str,
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> AnalyticsListResponse:
#     _enforce_client_scope(user, client_id)
#
#     total = (
#         await db.execute(
#             select(func.count(Analytics.id)).where(Analytics.client_id == client_id)
#         )
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(Analytics)
#             .where(Analytics.client_id == client_id)
#             .order_by(Analytics.date.desc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return AnalyticsListResponse(
#         items=[AnalyticsResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )
#
#
# @router.get("/{client_id}/intent-breakdown", response_model=IntentBreakdownListResponse)
# async def intent_breakdown(
#     client_id: str,
#     days: int = Query(default=7, ge=1, le=90),
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=500),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> IntentBreakdownListResponse:
#     _enforce_client_scope(user, client_id)
#
#     since_dt = datetime.now(timezone.utc) - timedelta(days=days)
#     date_expr = cast(IntentDecisionLog.created_at, Date)
#
#     grouped_stmt = (
#         select(
#             date_expr.label("day"),
#             IntentDecisionLog.intent.label("intent"),
#             func.count(IntentDecisionLog.id).label("count"),
#             func.avg(IntentDecisionLog.confidence).label("avg_confidence"),
#         )
#         .where(
#             IntentDecisionLog.client_id == client_id,
#             IntentDecisionLog.created_at >= since_dt,
#         )
#         .group_by(date_expr, IntentDecisionLog.intent)
#         .order_by(date_expr.desc(), IntentDecisionLog.intent.asc())
#     )
#
#     grouped_rows = (await db.execute(grouped_stmt)).all()
#     total = len(grouped_rows)
#     page_rows = grouped_rows[skip : skip + limit]
#
#     items: list[IntentBreakdownResponse] = []
#     for row in page_rows:
#         row_date = row.day if isinstance(row.day, date) else date.fromisoformat(str(row.day))
#         avg_conf = float(row.avg_confidence) if row.avg_confidence is not None else 0.0
#         items.append(
#             IntentBreakdownResponse(
#                 date=row_date,
#                 intent=row.intent,
#                 count=int(row.count),
#                 avg_confidence=avg_conf,
#             )
#         )
#
#     return IntentBreakdownListResponse(items=items, total=total, skip=skip, limit=limit)


from __future__ import annotations

"""
analytics.py — Analytics Router

Read-only endpoints for tenant performance dashboards.

Endpoints:
  GET /analytics/{client_id}                  — Daily rollup metrics (chats, leads, tokens, latency)
  GET /analytics/{client_id}/intent-breakdown — Per-day intent classifier distribution
  GET /analytics/{client_id}/summary          — Aggregated totals for a date range

All endpoints:
  - Require owner or admin JWT
  - Owner scoped to their own tenant
  - Support pagination (skip/limit)
"""

import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import Analytics, IntentDecisionLog, RoleEnum, User
from app.db.session import get_db
from app.schemas.analytics import (
    AnalyticsListResponse,
    AnalyticsResponse,
    IntentBreakdownListResponse,
    IntentBreakdownResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/analytics", tags=["analytics"])


# ── Auth guard ─────────────────────────────────────────────────────────────────

def _enforce_client_scope(user: User, client_id: str) -> None:
    """
    Admin can access any tenant's analytics.
    Owner can only access their own tenant.
    """
    if user.role == RoleEnum.admin:
        return
    if not user.client_id:
        raise HTTPException(status_code=403, detail="User has no tenant assigned.")
    if user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this client.")


# ── Daily rollup ───────────────────────────────────────────────────────────────

@router.get("/{client_id}", response_model=AnalyticsListResponse)
async def list_daily_analytics(
    client_id: str,
    date_from: date | None = Query(default=None, description="Filter from date (inclusive), format: YYYY-MM-DD"),
    date_to: date | None = Query(default=None, description="Filter to date (inclusive), format: YYYY-MM-DD"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> AnalyticsListResponse:
    """
    Return daily analytics rollups for a tenant.
    Each row = one day's totals: chats, leads captured, tokens used, avg retrieval latency.
    Ordered most-recent-first.
    """
    _enforce_client_scope(user, client_id)

    conditions = [Analytics.client_id == client_id]
    if date_from is not None:
        conditions.append(Analytics.date >= date_from)
    if date_to is not None:
        conditions.append(Analytics.date <= date_to)

    total = (
        await db.execute(select(func.count(Analytics.id)).where(*conditions))
    ).scalar_one()

    rows = (
        await db.execute(
            select(Analytics)
            .where(*conditions)
            .order_by(Analytics.date.desc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return AnalyticsListResponse(
        items=[AnalyticsResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


# ── Intent breakdown ───────────────────────────────────────────────────────────

@router.get("/{client_id}/intent-breakdown", response_model=IntentBreakdownListResponse)
async def intent_breakdown(
    client_id: str,
    days: int = Query(default=7, ge=1, le=90, description="Lookback window in days"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> IntentBreakdownListResponse:
    """
    Return per-day intent classifier distribution for a tenant.
    Shows how often each intent (general, lead_capture, support, pricing, etc.)
    was detected, with average classifier confidence per intent per day.

    Useful for:
      - Monitoring classifier drift
      - Understanding chat volume by intent type
      - Identifying days with unusual intent patterns
    """
    _enforce_client_scope(user, client_id)

    since_dt = datetime.now(timezone.utc) - timedelta(days=days)
    date_expr = cast(IntentDecisionLog.created_at, Date)

    grouped_stmt = (
        select(
            date_expr.label("day"),
            IntentDecisionLog.intent.label("intent"),
            func.count(IntentDecisionLog.id).label("count"),
            func.avg(IntentDecisionLog.confidence).label("avg_confidence"),
        )
        .where(
            IntentDecisionLog.client_id == client_id,
            IntentDecisionLog.created_at >= since_dt,
        )
        .group_by(date_expr, IntentDecisionLog.intent)
        .order_by(date_expr.desc(), IntentDecisionLog.intent.asc())
    )

    all_rows = (await db.execute(grouped_stmt)).all()
    total = len(all_rows)

    # Paginate in Python — GROUP BY result sets are small enough for this
    page_rows = all_rows[skip: skip + limit]

    items: list[IntentBreakdownResponse] = []
    for row in page_rows:
        row_date = (
            row.day
            if isinstance(row.day, date)
            else date.fromisoformat(str(row.day))
        )
        items.append(
            IntentBreakdownResponse(
                date=row_date,
                intent=row.intent,
                count=int(row.count),
                avg_confidence=round(float(row.avg_confidence or 0.0), 4),
            )
        )

    return IntentBreakdownListResponse(
        items=items,
        total=total,
        skip=skip,
        limit=limit,
    )


# ── Summary aggregation ────────────────────────────────────────────────────────

@router.get("/{client_id}/summary")
async def analytics_summary(
    client_id: str,
    days: int = Query(default=30, ge=1, le=365, description="Lookback window in days"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> dict:
    """
    Return aggregated totals for a tenant over a date range.
    Useful for dashboard KPI cards.

    Returns:
      total_chats      — sum of all chat sessions
      total_leads      — sum of captured leads
      total_tokens     — sum of tokens used (for cost estimation)
      avg_retrieval_ms — average RAG retrieval latency across days
      days_active      — number of days with at least one chat
      date_from        — start of window
      date_to          — today
    """
    _enforce_client_scope(user, client_id)

    today = date.today()
    date_from = today - timedelta(days=days)

    result = (
        await db.execute(
            select(
                func.sum(Analytics.total_chats).label("total_chats"),
                func.sum(Analytics.leads_captured).label("total_leads"),
                func.sum(Analytics.total_tokens).label("total_tokens"),
                func.avg(Analytics.avg_retrieval_ms).label("avg_retrieval_ms"),
                func.count(Analytics.id).label("days_active"),
            ).where(
                Analytics.client_id == client_id,
                Analytics.date >= date_from,
                Analytics.date <= today,
            )
        )
    ).one()

    return {
        "total_chats":      int(result.total_chats or 0),
        "total_leads":      int(result.total_leads or 0),
        "total_tokens":     int(result.total_tokens or 0),
        "avg_retrieval_ms": round(float(result.avg_retrieval_ms or 0.0), 1),
        "days_active":      int(result.days_active or 0),
        "date_from":        date_from.isoformat(),
        "date_to":          today.isoformat(),
        "window_days":      days,
    }