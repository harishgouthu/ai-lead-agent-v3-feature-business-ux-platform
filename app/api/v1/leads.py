"""Lead management endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import Lead, LeadStatus, RoleEnum, User
from app.db.session import get_db
from app.schemas.lead import LeadOut
from app.utils.csv_export import export_leads_to_csv

router = APIRouter()


def _enforce_client_scope(user: User, client_id: str) -> None:
    if user.role != RoleEnum.admin and user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this client")


@router.get("/{client_id}", response_model=list[LeadOut])
async def list_leads(
    client_id: str,
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> list[LeadOut]:
    """List leads with optional date filtering."""
    _enforce_client_scope(user, client_id)
    query = select(Lead).where(Lead.client_id == client_id)
    if start_date is not None:
        query = query.where(Lead.captured_at >= start_date)
    if end_date is not None:
        query = query.where(Lead.captured_at <= end_date)
    rows = (await db.execute(query.order_by(Lead.captured_at.desc()))).scalars().all()
    return [LeadOut.model_validate(row, from_attributes=True) for row in rows]


@router.patch("/{client_id}/{lead_id}/status", response_model=LeadOut)
async def update_lead_status(
    client_id: str,
    lead_id: int,
    status: LeadStatus,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> LeadOut:
    """Update lead status for a tenant-scoped lead."""
    _enforce_client_scope(user, client_id)
    lead = (
        await db.execute(select(Lead).where(Lead.id == lead_id, Lead.client_id == client_id))
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    lead.status = status
    await db.commit()
    await db.refresh(lead)
    return LeadOut.model_validate(lead, from_attributes=True)


@router.get("/{client_id}/export")
async def export_leads_csv(
    client_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> Response:
    """Export tenant leads as CSV."""
    _enforce_client_scope(user, client_id)
    leads = (await db.execute(select(Lead).where(Lead.client_id == client_id))).scalars().all()
    csv_content = export_leads_to_csv(leads)
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="leads-{client_id}.csv"'},
    )
