# from __future__ import annotations
#
# from fastapi import APIRouter, Depends, HTTPException, Query
# from sqlalchemy import func, select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.core.dependencies import require_owner_or_admin
# from app.db.models import NotificationDelivery, NotificationStatus, RoleEnum, User
# from app.db.session import get_db
# from app.schemas.notification import NotificationDeliveryListResponse, NotificationDeliveryResponse
# from app.services.notification import retry_delivery as retry_delivery_service
#
# router = APIRouter(prefix="/notifications", tags=["notifications"])
#
#
# def _enforce_client_scope(user: User, client_id: str) -> None:
#     if user.role != RoleEnum.admin and user.client_id != client_id:
#         raise HTTPException(status_code=403, detail="Not authorized for this client")
#
#
# @router.get("/{client_id}", response_model=NotificationDeliveryListResponse)
# async def list_notifications(
#     client_id: str,
#     status_filter: NotificationStatus | None = Query(default=None, alias="status"),
#     skip: int = Query(default=0, ge=0),
#     limit: int = Query(default=50, ge=1, le=200),
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> NotificationDeliveryListResponse:
#     _enforce_client_scope(user, client_id)
#
#     conditions = [NotificationDelivery.client_id == client_id]
#     if status_filter is not None:
#         conditions.append(NotificationDelivery.status == status_filter)
#
#     total = (
#         await db.execute(
#             select(func.count(NotificationDelivery.id)).where(*conditions)
#         )
#     ).scalar_one()
#
#     rows = (
#         await db.execute(
#             select(NotificationDelivery)
#             .where(*conditions)
#             .order_by(NotificationDelivery.created_at.desc(), NotificationDelivery.id.desc())
#             .offset(skip)
#             .limit(limit)
#         )
#     ).scalars().all()
#
#     return NotificationDeliveryListResponse(
#         items=[NotificationDeliveryResponse.model_validate(row) for row in rows],
#         total=int(total),
#         skip=skip,
#         limit=limit,
#     )
#
#
# @router.post("/{delivery_id}/retry", response_model=NotificationDeliveryResponse)
# async def retry_notification_delivery(
#     delivery_id: int,
#     db: AsyncSession = Depends(get_db),
#     user: User = Depends(require_owner_or_admin),
# ) -> NotificationDeliveryResponse:
#     delivery = (
#         await db.execute(select(NotificationDelivery).where(NotificationDelivery.id == delivery_id))
#     ).scalar_one_or_none()
#
#     if delivery is None:
#         raise HTTPException(status_code=404, detail="Notification delivery not found")
#
#     _enforce_client_scope(user, delivery.client_id)
#
#     if delivery.status == NotificationStatus.sent:
#         raise HTTPException(
#             status_code=409,
#             detail={
#                 "code": "ALREADY_DELIVERED",
#                 "message": "Delivery already sent; retry not needed.",
#             },
#         )
#
#     if delivery.attempt >= 5:
#         raise HTTPException(
#             status_code=409,
#             detail={
#                 "code": "MAX_RETRIES_REACHED",
#                 "message": "Maximum retry attempts reached.",
#             },
#         )
#
#     updated = await retry_delivery_service(delivery_id=delivery_id, db=db)
#     await db.commit()
#     return NotificationDeliveryResponse.model_validate(updated)








from __future__ import annotations

"""
notifications.py — Notification Delivery Router

Tracks outbound notifications (email / webhook / WhatsApp) triggered by lead capture.

Endpoints:
  GET  /notifications/{client_id}          — List deliveries with optional status filter
  POST /notifications/{delivery_id}/retry  — Retry a failed/bounced delivery

Route ordering note:
  /{client_id} and /{delivery_id}/retry use different path shapes so no conflict.
  delivery_id is an int — FastAPI will reject non-numeric values automatically.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import NotificationDelivery, NotificationStatus, RoleEnum, User
from app.db.session import get_db
from app.schemas.notification import NotificationDeliveryListResponse, NotificationDeliveryResponse
from app.services.notification import retry_delivery as retry_delivery_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["notifications"])

# Maximum retry attempts before a delivery is considered permanently failed
MAX_RETRY_ATTEMPTS = 5

# Statuses that are considered terminal — no retry allowed
_TERMINAL_STATUSES = {NotificationStatus.sent}

# Statuses eligible for retry
_RETRYABLE_STATUSES = {NotificationStatus.failed, NotificationStatus.bounced}


# ── Auth guard ─────────────────────────────────────────────────────────────────

def _enforce_client_scope(user: User, client_id: str) -> None:
    """
    Admin can access any tenant's notifications.
    Owner can only access their own tenant.
    """
    if user.role == RoleEnum.admin:
        return
    if not user.client_id:
        raise HTTPException(status_code=403, detail="User has no tenant assigned.")
    if user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this client.")


# ── List notifications ─────────────────────────────────────────────────────────

@router.get("/{client_id}", response_model=NotificationDeliveryListResponse)
async def list_notifications(
    client_id: str,
    status_filter: NotificationStatus | None = Query(
        default=None,
        alias="status",
        description="Filter by delivery status: pending | sent | failed | bounced",
    ),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> NotificationDeliveryListResponse:
    """
    List notification delivery records for a tenant.
    Useful for monitoring delivery health and identifying failures.
    """
    _enforce_client_scope(user, client_id)

    conditions = [NotificationDelivery.client_id == client_id]
    if status_filter is not None:
        conditions.append(NotificationDelivery.status == status_filter)

    total = (
        await db.execute(
            select(func.count(NotificationDelivery.id)).where(*conditions)
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(NotificationDelivery)
            .where(*conditions)
            .order_by(
                NotificationDelivery.created_at.desc(),
                NotificationDelivery.id.desc(),
            )
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return NotificationDeliveryListResponse(
        items=[NotificationDeliveryResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


# ── Retry delivery ─────────────────────────────────────────────────────────────

@router.post(
    "/{delivery_id}/retry",
    response_model=NotificationDeliveryResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_notification_delivery(
    delivery_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> NotificationDeliveryResponse:
    """
    Manually retry a failed or bounced notification delivery.

    Rules:
      - Already sent deliveries cannot be retried (idempotency)
      - Pending deliveries are already queued — no retry needed
      - Deliveries that have hit MAX_RETRY_ATTEMPTS are permanently failed
      - Only failed or bounced deliveries are retryable
    """
    delivery = (
        await db.execute(
            select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
        )
    ).scalar_one_or_none()

    if delivery is None:
        raise HTTPException(status_code=404, detail="Notification delivery not found.")

    # Auth check after fetch — so we don't reveal existence of other tenants' records
    _enforce_client_scope(user, delivery.client_id)

    # Terminal status check
    if delivery.status in _TERMINAL_STATUSES:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ALREADY_DELIVERED",
                "message": "Delivery already sent successfully — retry not needed.",
            },
        )

    # Pending means it's already queued — no action needed
    if delivery.status == NotificationStatus.pending:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DELIVERY_PENDING",
                "message": "Delivery is already queued — retry not needed.",
            },
        )

    # Max attempts guard
    if delivery.attempt >= MAX_RETRY_ATTEMPTS:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "MAX_RETRIES_REACHED",
                "message": f"Maximum retry attempts ({MAX_RETRY_ATTEMPTS}) reached. "
                           "Please check recipient details or contact support.",
            },
        )

    # Only explicitly retryable statuses proceed
    if delivery.status not in _RETRYABLE_STATUSES:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "NOT_RETRYABLE",
                "message": f"Delivery with status '{delivery.status.value}' cannot be retried.",
            },
        )

    updated = await retry_delivery_service(delivery_id=delivery_id, db=db)
    await db.commit()

    logger.info(
        "Notification retry queued: delivery_id=%s client_id=%s channel=%s attempt=%s",
        delivery_id,
        delivery.client_id,
        delivery.channel.value,
        delivery.attempt + 1,
    )

    return NotificationDeliveryResponse.model_validate(updated)