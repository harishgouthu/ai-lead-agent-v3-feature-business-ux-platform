from __future__ import annotations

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

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _enforce_client_scope(user: User, client_id: str) -> None:
    if user.role != RoleEnum.admin and user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this client")


@router.get("/{client_id}", response_model=AnalyticsListResponse)
async def list_daily_analytics(
    client_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> AnalyticsListResponse:
    _enforce_client_scope(user, client_id)

    total = (
        await db.execute(
            select(func.count(Analytics.id)).where(Analytics.client_id == client_id)
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(Analytics)
            .where(Analytics.client_id == client_id)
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


@router.get("/{client_id}/intent-breakdown", response_model=IntentBreakdownListResponse)
async def intent_breakdown(
    client_id: str,
    days: int = Query(default=7, ge=1, le=90),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> IntentBreakdownListResponse:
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

    grouped_rows = (await db.execute(grouped_stmt)).all()
    total = len(grouped_rows)
    page_rows = grouped_rows[skip : skip + limit]

    items: list[IntentBreakdownResponse] = []
    for row in page_rows:
        row_date = row.day if isinstance(row.day, date) else date.fromisoformat(str(row.day))
        avg_conf = float(row.avg_confidence) if row.avg_confidence is not None else 0.0
        items.append(
            IntentBreakdownResponse(
                date=row_date,
                intent=row.intent,
                count=int(row.count),
                avg_confidence=avg_conf,
            )
        )

    return IntentBreakdownListResponse(items=items, total=total, skip=skip, limit=limit)
