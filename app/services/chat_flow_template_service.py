from __future__ import annotations
import logging

logger = logging.getLogger(__name__)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    BusinessCategory,
    ChatFlowTemplate,
)


class ChatFlowTemplateService:

    @staticmethod
    async def get_templates_by_category(
        db: AsyncSession,
        *,
        category: BusinessCategory,
    ) -> list[ChatFlowTemplate]:

        stmt = (
            select(ChatFlowTemplate)
            .where(
                ChatFlowTemplate.business_category
                == category,
                ChatFlowTemplate.is_system_template.is_(True),
                ChatFlowTemplate.is_active.is_(True),
                ChatFlowTemplate.deleted_at.is_(None),
            )
            .order_by(
                ChatFlowTemplate.is_recommended.desc(),
                ChatFlowTemplate.priority.asc(),
            )
        )

        result = await db.execute(stmt)

        return list(result.scalars().all())

    @staticmethod
    async def get_template(
        db: AsyncSession,
        *,
        template_id: int,
    ) -> ChatFlowTemplate | None:

        stmt = (
            select(ChatFlowTemplate)
            .where(
                ChatFlowTemplate.id == template_id,
                ChatFlowTemplate.is_active.is_(True),
                ChatFlowTemplate.deleted_at.is_(None),
            )
        )

        result = await db.execute(stmt)

        return result.scalar_one_or_none()