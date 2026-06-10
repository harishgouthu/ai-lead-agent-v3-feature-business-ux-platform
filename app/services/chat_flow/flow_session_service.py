from __future__ import annotations
import logging

logger = logging.getLogger(__name__)
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ChatFlowSession,
    ChatFlowTemplate,
)
from app.services.chat_flow.exceptions import ActiveFlowAlreadyExistsError
from sqlalchemy.orm import selectinload

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class FlowSessionService:
    """
    ChatFlowSession database service.

    Responsibilities:
    - Create flow sessions
    - Fetch active flow sessions
    - Update flow progress
    - Pause / Resume flows
    - Complete flows
    - Abandon flows

    Notes:
    - No business logic
    - No orchestration logic
    - No commits (caller owns transaction)
    """


    @staticmethod
    async def get_active_flow_session(
            db: AsyncSession,
            session_id: str,
    ) -> ChatFlowSession | None:

        stmt = (
            select(ChatFlowSession)
            .options(
                selectinload(ChatFlowSession.flow_template)
            )
            .where(
                ChatFlowSession.session_id == session_id,
                ChatFlowSession.status == "active",
            )
            .order_by(
                ChatFlowSession.started_at.desc()
            )
            .limit(1)
        )

        result = await db.execute(stmt)

        flow_session = result.scalar_one_or_none()

        logger.warning(
            "ACTIVE_FLOW_LOOKUP",
            extra={
                "session_id": session_id,
                "found": bool(flow_session),
                "flow_session_id": (
                    str(flow_session.id)
                    if flow_session
                    else None
                ),
            },
        )

        return flow_session

    @staticmethod
    async def create_flow_session(
        db: AsyncSession,
        *,
        session_id: str,
        client_id: str,
        flow_template: ChatFlowTemplate,
        trigger_source: str = "quick_action",
        detected_language: str | None = None,
    ) -> ChatFlowSession:
        """
        Creates a new active flow session.

        Raises:
            ValueError:
                If another active flow already exists.
        """

        existing = await FlowSessionService.get_active_flow_session(
            db=db,
            session_id=session_id,
        )

        if existing:
            raise ActiveFlowAlreadyExistsError(
                f"Active flow already exists for session '{session_id}' "
                f"(flow_session_id={existing.id})"
            )

        flow_session = ChatFlowSession(
            session_id=session_id,
            client_id=client_id,
            flow_template_id=flow_template.id,
            flow_template_version=flow_template.version,
            total_steps=flow_template.total_steps,
            current_step=0,
            collected_data={},
            skipped_steps=[],
            status="active",
            trigger_source=trigger_source,
            step_history=[],
            detected_language=detected_language,
            started_at=utcnow(),

        )

        db.add(flow_session)

        await db.flush()
        await db.refresh(flow_session)
        logger.warning(
            "FLOW_SESSION_CREATED",
            extra={
                "flow_session_id": flow_session.id,
                "flow_template_id": flow_template.id,
                "flow_name": flow_template.flow_name,
                "session_id": session_id,
                "client_id": client_id,
                "trigger_source": trigger_source,
                "current_step": flow_session.current_step,
                "total_steps": flow_session.total_steps,
            },
        )
        return flow_session

    @staticmethod
    async def update_flow_session(
        db: AsyncSession,
        flow_session: ChatFlowSession,
        *,
        current_step: int | None = None,
        collected_data: dict[str, Any] | None = None,
        step_history: list[dict[str, Any]] | None = None,
        status: str | None = None,
    ) -> ChatFlowSession:
        """
        Updates flow progress.
        """

        if current_step is not None:
            flow_session.current_step = current_step

        if collected_data is not None:
            flow_session.collected_data = collected_data

        if step_history is not None:
            flow_session.step_history = step_history

        if status is not None:
            flow_session.status = status

        flow_session.last_step_at = utcnow()

        await db.flush()
        await db.refresh(flow_session)

        return flow_session

    @staticmethod
    async def complete_flow_session(
        db: AsyncSession,
        flow_session: ChatFlowSession,
        lead_id: int | None = None,
    ) -> ChatFlowSession:
        """
        Marks flow as completed.
        """

        flow_session.status = "completed"
        flow_session.completed_at = utcnow()
        flow_session.last_step_at = utcnow()

        if lead_id is not None:
            flow_session.lead_id = lead_id

        await db.flush()
        await db.refresh(flow_session)

        return flow_session

    @staticmethod
    async def pause_flow_session(
        db: AsyncSession,
        flow_session: ChatFlowSession,
    ) -> ChatFlowSession:
        """
        Pause active flow.
        """

        flow_session.status = "paused"
        flow_session.last_step_at = utcnow()

        await db.flush()
        await db.refresh(flow_session)

        return flow_session

    @staticmethod
    async def resume_flow_session(
        db: AsyncSession,
        flow_session: ChatFlowSession,
    ) -> ChatFlowSession:
        """
        Resume paused flow.
        """

        flow_session.status = "active"
        flow_session.last_step_at = utcnow()

        await db.flush()
        await db.refresh(flow_session)

        return flow_session

    @staticmethod
    async def abandon_flow_session(
        db: AsyncSession,
        flow_session: ChatFlowSession,
    ) -> ChatFlowSession:
        """
        Mark flow abandoned.
        """

        flow_session.status = "abandoned"
        flow_session.abandoned_at = utcnow()
        flow_session.last_step_at = utcnow()

        await db.flush()
        await db.refresh(flow_session)

        return flow_session

    @staticmethod
    async def cancel_flow_session(
            db: AsyncSession,
            flow_session: ChatFlowSession,
    ) -> ChatFlowSession:
        """
        Mark flow cancelled.

        Used when user intentionally starts
        another guided flow while one is active.
        """

        flow_session.status = "cancelled"
        flow_session.last_step_at = utcnow()

        await db.flush()
        await db.refresh(flow_session)

        logger.warning(
            "FLOW_CANCELLED",
            extra={
                "flow_session_id": flow_session.id,
                "flow_template_id": flow_session.flow_template_id,
            },
        )

        return flow_session