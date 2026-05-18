from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ChatSession,
    LeadFSMState,
)

from app.services.language_intelligence import (
    LanguageIntelligenceEngine,
)


language_engine = (
    LanguageIntelligenceEngine()
)


@dataclass(slots=True)
class SessionPipelineResult:
    session: ChatSession
    session_id: str
    context_data: dict[str, Any]


class SessionPipeline:

    async def run(
        self,
        db: AsyncSession,
        *,
        client_id: str,
        session_external_id: str,
        channel,
        clean_message: str,
        control_decision,
    ) -> SessionPipelineResult:

        session = (
            await db.execute(
                select(ChatSession)
                .with_for_update()
                .where(
                    ChatSession.client_id == client_id,
                    ChatSession.external_id == session_external_id,
                )
            )
        ).scalar_one_or_none()

        if session is None:

            session = ChatSession(
                client_id=client_id,
                external_id=session_external_id,
                channel=channel,
                lead_fsm_state=LeadFSMState.idle,
                context_data={
                    "initial_query": clean_message,
                },
            )

            db.add(session)

            await db.flush()

        session_id = str(session.id)

        context_data = dict(
            session.context_data or {}
        )

        existing_lang = context_data.get(
            "user_language"
        )

        language_result = (
            language_engine.detect_route(
                text=clean_message,
                fallback_language="en",
                existing_language=existing_lang,
            )
        )

        detected_language = (
            language_result.get("language")
            or existing_lang
            or "en"
        )

        if (
            control_decision.action
            == "language_switch"
            and control_decision.language
        ):

            context_data["user_language"] = (
                control_decision.language
            )

            context_data["language_lock"] = True

            context_data[
                "language_lock_source"
            ] = (
                "explicit_user_command"
            )

        elif (
            context_data.get("language_lock")
            and existing_lang
        ):

            context_data["user_language"] = (
                str(existing_lang)
            )

        else:

            context_data["user_language"] = (
                detected_language
            )

        context_data["script_type"] = (
            language_result.get("script")
            or "roman"
        )

        context_data["control_action"] = (
            control_decision.action
        )

        context_data[
            "authoritative_language"
        ] = (
            context_data.get(
                "user_language",
                "en",
            )
        )

        session.context_data = context_data

        if isinstance(
            session.context_data,
            dict,
        ):
            session.context_data.setdefault(
                "initial_query",
                clean_message,
            )

        return SessionPipelineResult(
            session=session,
            session_id=session_id,
            context_data=context_data,
        )