from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_owner_or_admin
from app.db.models import NotificationDelivery, NotificationStatus, RoleEnum, User
from app.db.session import get_db
from app.schemas.notification import NotificationDeliveryListResponse, NotificationDeliveryResponse
from app.services.notification import retry_delivery as retry_delivery_service

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _enforce_client_scope(user: User, client_id: str) -> None:
    if user.role != RoleEnum.admin and user.client_id != client_id:
        raise HTTPException(status_code=403, detail="Not authorized for this client")


@router.get("/{client_id}", response_model=NotificationDeliveryListResponse)
async def list_notifications(
    client_id: str,
    status_filter: NotificationStatus | None = Query(default=None, alias="status"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> NotificationDeliveryListResponse:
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
            .order_by(NotificationDelivery.created_at.desc(), NotificationDelivery.id.desc())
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


@router.post("/{delivery_id}/retry", response_model=NotificationDeliveryResponse)
async def retry_notification_delivery(
    delivery_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_owner_or_admin),
) -> NotificationDeliveryResponse:
    delivery = (
        await db.execute(select(NotificationDelivery).where(NotificationDelivery.id == delivery_id))
    ).scalar_one_or_none()

    if delivery is None:
        raise HTTPException(status_code=404, detail="Notification delivery not found")

    _enforce_client_scope(user, delivery.client_id)

    if delivery.status == NotificationStatus.sent:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ALREADY_DELIVERED",
                "message": "Delivery already sent; retry not needed.",
            },
        )

    if delivery.attempt >= 5:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "MAX_RETRIES_REACHED",
                "message": "Maximum retry attempts reached.",
            },
        )

    updated = await retry_delivery_service(delivery_id=delivery_id, db=db)
    await db.commit()
    return NotificationDeliveryResponse.model_validate(updated)
