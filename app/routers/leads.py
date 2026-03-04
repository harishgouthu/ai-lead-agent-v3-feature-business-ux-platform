# from __future__ import annotations
#
# import csv
# import io
# from datetime import datetime
#
# from fastapi import APIRouter, Depends, HTTPException, Query, Response
# from sqlalchemy import and_, func, select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.dependencies import require_owner_or_admin
# from app.db.models import Lead, LeadFlowEvent, LeadStatus, RoleEnum, User
# from app.db.session import get_db
# from app.schemas.lead import (
#     LeadFlowEventListResponse,
#     LeadFlowEventResponse,
#     LeadListResponse,
#     LeadResponse,
#     LeadStatusUpdateRequest,
# )
#
# router = APIRouter(prefix="/leads", tags=["leads"])
#
#
# def _enforce_client_scope(user: User, client_id: str) -> None:
#     if user.role != RoleEnum.admin and user.client_id != client_id:
#         raise HTTPException(status_code=403, detail="Not authorized for this client")
#
#
# @router.get("/{client_id}", response_model=LeadListResponse)
# async def list_leads(
#     client_id: str,
#     status: LeadStatus | None = Query(default=None),
#     date_from: datetime | None = Query(default=None),
#     date_to: datetime | None = Query(default=None),
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> LeadListResponse:
#     _enforce_client_scope(user, client_id)
#
#     conditions = [Lead.client_id == client_id]
#     if status is not None:
#         conditions.append(Lead.status == status)
#     if date_from is not None:
#         conditions.append(Lead.captured_at >= date_from)
#     if date_to is not None:
#         conditions.append(Lead.captured_at <= date_to)
#
#     where_clause = and_(*conditions)
#
#     total = (await db.execute(select(func.count(Lead.id)).where(where_clause))).scalar_one()
#     rows = (
#         await db.execute(
#             select(Lead)
#             .where(where_clause)
#             .order_by(Lead.captured_at.desc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return LeadListResponse(
#         items=[LeadResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )
#
#
# @router.patch("/{client_id}/{lead_id}/status", response_model=LeadResponse)
# async def update_lead_status(
#     client_id: str,
#     lead_id: int,
#     payload: LeadStatusUpdateRequest,
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> LeadResponse:
#     _enforce_client_scope(user, client_id)
#
#     lead = (
#         await db.execute(
#             select(Lead).where(
#                 Lead.id == lead_id,
#                 Lead.client_id == client_id,
#             )
#         )
#     ).scalar_one_or_none()
#     if lead is None:
#         raise HTTPException(status_code=404, detail="Lead not found")
#
#     lead.status = payload.status
#     if payload.notes is not None:
#         lead.notes = payload.notes
#
#     await db.commit()
#     return LeadResponse.model_validate(lead)
#
#
# @router.get("/{client_id}/export")
# async def export_leads_csv(
#     client_id: str,
#     status: LeadStatus | None = Query(default=None),
#     date_from: datetime | None = Query(default=None),
#     date_to: datetime | None = Query(default=None),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> Response:
#     _enforce_client_scope(user, client_id)
#
#     conditions = [Lead.client_id == client_id]
#     if status is not None:
#         conditions.append(Lead.status == status)
#     if date_from is not None:
#         conditions.append(Lead.captured_at >= date_from)
#     if date_to is not None:
#         conditions.append(Lead.captured_at <= date_to)
#
#     leads = (
#         await db.execute(
#             select(Lead)
#             .where(and_(*conditions))
#             .order_by(Lead.captured_at.desc())
#         )
#     ).scalars().all()
#
#     buffer = io.StringIO()
#     writer = csv.writer(buffer)
#     writer.writerow(["id", "name", "phone", "email", "requirement", "source", "status", "captured_at"])
#
#     for lead in leads:
#         writer.writerow(
#             [
#                 lead.id,
#                 lead.name,
#                 lead.phone,
#                 lead.email or "",
#                 lead.requirement,
#                 lead.source.value if hasattr(lead.source, "value") else lead.source,
#                 lead.status.value if hasattr(lead.status, "value") else lead.status,
#                 lead.captured_at.isoformat(),
#             ]
#         )
#
#     return Response(
#         content=buffer.getvalue(),
#         media_type="text/csv",
#         headers={"Content-Disposition": f'attachment; filename="leads-{client_id}.csv"'},
#     )
#
#
# @router.get("/{client_id}/{lead_id}/flow", response_model=LeadFlowEventListResponse)
# async def get_lead_flow(
#     client_id: str,
#     lead_id: int,
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> LeadFlowEventListResponse:
#     _enforce_client_scope(user, client_id)
#
#     lead_exists = (
#         await db.execute(
#             select(Lead.id).where(
#                 Lead.id == lead_id,
#                 Lead.client_id == client_id,
#             )
#         )
#     ).scalar_one_or_none()
#     if lead_exists is None:
#         raise HTTPException(status_code=404, detail="Lead not found")
#
#     total = (
#         await db.execute(
#             select(func.count(LeadFlowEvent.id)).where(
#                 LeadFlowEvent.client_id == client_id,
#                 LeadFlowEvent.lead_id == lead_id,
#             )
#         )
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(LeadFlowEvent)
#             .where(
#                 LeadFlowEvent.client_id == client_id,
#                 LeadFlowEvent.lead_id == lead_id,
#             )
#             .order_by(LeadFlowEvent.created_at.asc(), LeadFlowEvent.id.asc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return LeadFlowEventListResponse(
#         items=[LeadFlowEventResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )




from __future__ import annotations

"""
leads.py — Lead Pipeline Router

All endpoints are owner/admin scoped.
Leads are captured by the chat orchestrator and managed here.

Endpoints:
  GET    /leads/{client_id}                    — List leads with filters
  PATCH  /leads/{client_id}/{lead_id}/status   — Update lead status + notes
  GET    /leads/{client_id}/export             — Export leads as CSV
  GET    /leads/{client_id}/{lead_id}/flow     — Get FSM event history for a lead

Route ordering note:
  /{client_id}/export must be defined BEFORE /{client_id}/{lead_id}/flow
  to prevent FastAPI matching "export" as a lead_id.
"""

import csv
import io
import logging
from datetime import datetime, timezone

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

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/leads", tags=["leads"])

# Max rows returned in a single CSV export — prevents OOM on large tenants
CSV_EXPORT_LIMIT = 10_000


# ── Auth guard ─────────────────────────────────────────────────────────────────

def _enforce_client_scope(user: User, client_id: str) -> None:
    """
    Admin can access any tenant.
    Owner can only access their own tenant.
    Guards against cross-tenant data access.
    """
    if user.role == RoleEnum.admin:
        return
    if not user.client_id:
        raise HTTPException(status_code=403, detail="User has no tenant assigned.")
    if user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this client.")


# ── Filter builder ─────────────────────────────────────────────────────────────

def _build_lead_filters(
    client_id: str,
    status: LeadStatus | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> list:
    """
    Build SQLAlchemy filter conditions for lead queries.
    Shared between list and export endpoints to keep logic DRY.
    Naive datetimes are treated as UTC.
    """
    conditions = [Lead.client_id == client_id]

    if status is not None:
        conditions.append(Lead.status == status)

    if date_from is not None:
        if date_from.tzinfo is None:
            date_from = date_from.replace(tzinfo=timezone.utc)
        conditions.append(Lead.captured_at >= date_from)

    if date_to is not None:
        if date_to.tzinfo is None:
            date_to = date_to.replace(tzinfo=timezone.utc)
        conditions.append(Lead.captured_at <= date_to)

    return conditions


def _validate_date_range(date_from: datetime | None, date_to: datetime | None) -> None:
    """Reject invalid ranges where date_from is greater than date_to."""
    if date_from is None or date_to is None:
        return

    left = date_from if date_from.tzinfo else date_from.replace(tzinfo=timezone.utc)
    right = date_to if date_to.tzinfo else date_to.replace(tzinfo=timezone.utc)

    if left > right:
        raise HTTPException(status_code=400, detail="date_from must be less than or equal to date_to.")


# ── List leads ─────────────────────────────────────────────────────────────────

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
    """
    List leads for a tenant with optional filters.
    Supports filtering by status, date range, with pagination.
    """
    _enforce_client_scope(user, client_id)
    _validate_date_range(date_from, date_to)

    where_clause = and_(*_build_lead_filters(client_id, status, date_from, date_to))

    total = (
        await db.execute(select(func.count(Lead.id)).where(where_clause))
    ).scalar_one()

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


# ── Export CSV ─────────────────────────────────────────────────────────────────
# NOTE: defined BEFORE /{client_id}/{lead_id}/flow to avoid route conflict.

@router.get("/{client_id}/export")
async def export_leads_csv(
    client_id: str,
    status: LeadStatus | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> Response:
    """
    Export leads as a CSV file.
    Capped at CSV_EXPORT_LIMIT rows to prevent OOM on large tenants.
    For full exports beyond the limit, use a background job.
    """
    _enforce_client_scope(user, client_id)
    _validate_date_range(date_from, date_to)

    where_clause = and_(*_build_lead_filters(client_id, status, date_from, date_to))

    leads = (
        await db.execute(
            select(Lead)
            .where(where_clause)
            .order_by(Lead.captured_at.desc())
            .limit(CSV_EXPORT_LIMIT)
        )
    ).scalars().all()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "id", "name", "phone", "email",
        "requirement", "source", "status", "captured_at", "notes",
    ])

    for lead in leads:
        writer.writerow([
            lead.id,
            lead.name,
            lead.phone,
            lead.email or "",
            lead.requirement,
            lead.source.value if hasattr(lead.source, "value") else str(lead.source),
            lead.status.value if hasattr(lead.status, "value") else str(lead.status),
            lead.captured_at.isoformat(),
            lead.notes or "",
        ])

    logger.info(
        "CSV export: client_id=%s rows=%d filters={status=%s, date_from=%s, date_to=%s}",
        client_id, len(leads), status, date_from, date_to,
    )

    headers = {
        "Content-Disposition": f'attachment; filename="leads-{client_id}.csv"',
    }
    # Warn in header if export was capped
    if len(leads) == CSV_EXPORT_LIMIT:
        headers["X-Export-Truncated"] = "true"
        headers["X-Export-Limit"] = str(CSV_EXPORT_LIMIT)

    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers=headers,
    )


# ── Update lead status ─────────────────────────────────────────────────────────

@router.patch("/{client_id}/{lead_id}/status", response_model=LeadResponse)
async def update_lead_status(
    client_id: str,
    lead_id: int,
    payload: LeadStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> LeadResponse:
    """
    Update the CRM status of a lead (new → contacted → converted / rejected).
    Optionally attach internal notes.
    """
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
        raise HTTPException(status_code=404, detail="Lead not found.")

    lead.status = payload.status
    if payload.notes is not None:
        lead.notes = payload.notes

    await db.commit()

    logger.info(
        "Lead status updated: lead_id=%s client_id=%s status=%s updated_by=%s",
        lead_id, client_id, payload.status.value, user.email,
    )

    return LeadResponse.model_validate(lead)


# ── Lead flow events ───────────────────────────────────────────────────────────

@router.get("/{client_id}/{lead_id}/flow", response_model=LeadFlowEventListResponse)
async def get_lead_flow(
    client_id: str,
    lead_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> LeadFlowEventListResponse:
    """
    Get the full FSM event history for a lead.
    Shows every state transition from IDLE → COLLECTING → CONFIRMING → CAPTURED.
    field_value is PII-masked at write time — safe to return here.
    """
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
        raise HTTPException(status_code=404, detail="Lead not found.")

    base_where = [
        LeadFlowEvent.client_id == client_id,
        LeadFlowEvent.lead_id == lead_id,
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