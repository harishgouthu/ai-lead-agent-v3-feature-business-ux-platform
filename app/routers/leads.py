from __future__ import annotations

import csv
import io
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import Lead, LeadFlowEvent, LeadStatus, RoleEnum, User
from app.db.session import get_db
from app.schemas.lead import (
    LeadFlowEventListResponse,
    LeadFlowEventResponse,
    LeadListResponse,
    LeadResponse,
    LeadStatusUpdateRequest,
)

router = APIRouter(prefix="/leads", tags=["leads"])


def _enforce_client_scope(user: User, client_id: str) -> None:
    if user.role != RoleEnum.admin and user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this client")


@router.get("/{client_id}", response_model=LeadListResponse)
async def list_leads(
    client_id: str,
    status: LeadStatus | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> LeadListResponse:
    _enforce_client_scope(user, client_id)

    conditions = [Lead.client_id == client_id]
    if status is not None:
        conditions.append(Lead.status == status)
    if date_from is not None:
        conditions.append(Lead.captured_at >= date_from)
    if date_to is not None:
        conditions.append(Lead.captured_at <= date_to)

    where_clause = and_(*conditions)

    total = (await db.execute(select(func.count(Lead.id)).where(where_clause))).scalar_one()
    rows = (
        await db.execute(
            select(Lead)
            .where(where_clause)
            .order_by(Lead.captured_at.desc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return LeadListResponse(
        items=[LeadResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


@router.patch("/{client_id}/{lead_id}/status", response_model=LeadResponse)
async def update_lead_status(
    client_id: str,
    lead_id: int,
    payload: LeadStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> LeadResponse:
    _enforce_client_scope(user, client_id)

    lead = (
        await db.execute(
            select(Lead).where(
                Lead.id == lead_id,
                Lead.client_id == client_id,
            )
        )
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    lead.status = payload.status
    if payload.notes is not None:
        lead.notes = payload.notes

    await db.commit()
    return LeadResponse.model_validate(lead)


@router.get("/{client_id}/export")
async def export_leads_csv(
    client_id: str,
    status: LeadStatus | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> Response:
    _enforce_client_scope(user, client_id)

    conditions = [Lead.client_id == client_id]
    if status is not None:
        conditions.append(Lead.status == status)
    if date_from is not None:
        conditions.append(Lead.captured_at >= date_from)
    if date_to is not None:
        conditions.append(Lead.captured_at <= date_to)

    leads = (
        await db.execute(
            select(Lead)
            .where(and_(*conditions))
            .order_by(Lead.captured_at.desc())
        )
    ).scalars().all()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "name", "phone", "email", "requirement", "source", "status", "captured_at"])

    for lead in leads:
        writer.writerow(
            [
                lead.id,
                lead.name,
                lead.phone,
                lead.email or "",
                lead.requirement,
                lead.source.value if hasattr(lead.source, "value") else lead.source,
                lead.status.value if hasattr(lead.status, "value") else lead.status,
                lead.captured_at.isoformat(),
            ]
        )

    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="leads-{client_id}.csv"'},
    )


@router.get("/{client_id}/{lead_id}/flow", response_model=LeadFlowEventListResponse)
async def get_lead_flow(
    client_id: str,
    lead_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> LeadFlowEventListResponse:
    _enforce_client_scope(user, client_id)

    lead_exists = (
        await db.execute(
            select(Lead.id).where(
                Lead.id == lead_id,
                Lead.client_id == client_id,
            )
        )
    ).scalar_one_or_none()
    if lead_exists is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    total = (
        await db.execute(
            select(func.count(LeadFlowEvent.id)).where(
                LeadFlowEvent.client_id == client_id,
                LeadFlowEvent.lead_id == lead_id,
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(LeadFlowEvent)
            .where(
                LeadFlowEvent.client_id == client_id,
                LeadFlowEvent.lead_id == lead_id,
            )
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
