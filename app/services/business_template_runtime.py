from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BusinessTemplate

logger = logging.getLogger(__name__)


class BusinessTemplateRuntimeService:
    """
    Resolves the BusinessTemplate used by the runtime.

    Current implementation:
        - Returns the client's default/active BusinessTemplate.

    Future implementation:
        - Can resolve by widget, telegram bot, whatsapp,
          api key, business_template_id, etc.

    The runtime should always obtain the BusinessTemplate
    through this service instead of querying the database
    directly.
    """

    @staticmethod
    async def resolve(
        db: AsyncSession,
        *,
        client_id: str,
        business_template_id: int | None = None,
    ) -> BusinessTemplate | None:
        """
        Resolve the BusinessTemplate for the current request.

        Resolution order:

        1. Explicit business_template_id
        2. Default/Active client BusinessTemplate (current implementation)

        Returns
        -------
        BusinessTemplate | None
        """

        # ---------------------------------------------------------
        # Future runtime
        # ---------------------------------------------------------

        if business_template_id is not None:

            stmt = (
                select(BusinessTemplate)
                .where(
                    BusinessTemplate.id == business_template_id,
                    BusinessTemplate.client_id == client_id,
                )
                .limit(1)
            )

            result = await db.execute(stmt)

            return result.scalar_one_or_none()

        # ---------------------------------------------------------
        # Current runtime
        # ---------------------------------------------------------

        stmt = (
            select(BusinessTemplate)
            .where(
                BusinessTemplate.client_id == client_id,
            )
            .order_by(
                BusinessTemplate.is_default.desc(),
                BusinessTemplate.display_order.asc(),
                BusinessTemplate.id.asc(),
            )
            .limit(1)
        )

        result = await db.execute(stmt)

        business_template = result.scalar_one_or_none()

        if business_template is None:
            logger.warning(
                "No BusinessTemplate found",
                extra={
                    "client_id": client_id,
                },
            )

        return business_template