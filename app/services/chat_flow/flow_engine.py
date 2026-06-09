from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


from app.services.chat_flow.dynamic_option_service import (
    DynamicOptionService,
)

from app.services.chat_flow.exceptions import (
    FlowValidationError,
    StepRequiredError, DynamicOptionSourceError, DynamicOptionResolutionError, FlowCompletedError, FlowAbandonedError,
    FlowPausedError, FlowConfigurationError,
)

from app.services.chat_flow.flow_session_service import (
    FlowSessionService,
)

from app.services.chat_flow.schemas import (
    FlowAnswerResult,
    FlowCompletionResult,
    FlowResponse,
    FlowStep,
)
from app.services.orchestration.helpers.fsm_translations import _fsm_text


class FlowEngine:
    """
    Executes guided chat flows.

    Responsibilities:
    - Start flow
    - Load current step
    - Validate answers
    - Save answers
    - Advance flow
    - Complete flow
    """

    @staticmethod
    def _build_flow_step(raw_step: dict) -> FlowStep:
        return FlowStep(
            step_number=raw_step["step_number"],
            field_name=raw_step["field_name"],
            question_key=raw_step["question_key"],
            required=raw_step.get("required", True),
            options=raw_step.get("options", []),
            input_type=raw_step.get("input_type"),
            dynamic_source=raw_step.get("dynamic_source"),
        )

    @classmethod
    async def start_flow(
        cls,
        db,
        *,
        session_id: str,
        client_id: str,
        flow_template,
        language: str = "en",
        trigger_source: str = "quick_action",
    ) -> FlowResponse:

        if not flow_template.steps:
            raise FlowConfigurationError(
                "Flow template contains no steps."
            )

        flow_session = await FlowSessionService.create_flow_session(
            db=db,
            session_id=session_id,
            client_id=client_id,
            flow_template=flow_template,
            trigger_source=trigger_source,
            detected_language=language,
        )
        logger.warning(
            "FLOW_STARTED",
            extra={
                "flow_name": flow_template.flow_name,
                "session_id": session_id,
                "client_id": client_id,
                "trigger_source": trigger_source,
            },
        )
        first_step = cls._build_flow_step(
            flow_template.steps[0]
        )

        options = await cls._get_step_options(
            db=db,
            client_id=client_id,
            step=first_step,
        )
        logger.warning(
            "FLOW_FIRST_STEP",
            extra={
                "flow_name": flow_template.flow_name,
                "field_name": first_step.field_name,
                "question_key": first_step.question_key,
                "options": options,
            },
        )
        return FlowResponse(
            message=_fsm_text(
                first_step.question_key,
                language,
            ),
            current_step=1,
            total_steps=flow_template.total_steps,
            options=options,
            flow_session_id=flow_session.id,
            field_name=first_step.field_name,
        )

    @classmethod
    async def process_answer(
            cls,
            db,
            *,
            flow_session,
            answer: str,
    ) -> FlowAnswerResult:

        if flow_session.status == "completed":
            raise FlowCompletedError()

        if flow_session.status == "abandoned":
            raise FlowAbandonedError()

        if flow_session.status == "paused":
            raise FlowPausedError()

        template = flow_session.flow_template

        current_index = flow_session.current_step

        if current_index >= template.total_steps:
            completion = await cls.complete_flow(
                db=db,
                flow_session=flow_session,
            )

            return FlowAnswerResult(
                response=FlowResponse(
                    message=completion.completion_message,
                    current_step=template.total_steps,
                    total_steps=template.total_steps,
                    flow_completed=True,
                    trigger_lead_capture=completion.trigger_lead_capture,
                    flow_session_id=flow_session.id,
                ),
                collected_data=flow_session.collected_data,
            )

        step = cls._build_flow_step(
            template.steps[current_index]
        )

        # ----------------------------------------------------------
        # Resolve options before validation
        # Supports both:
        # - static options
        # - dynamic_source options
        # ----------------------------------------------------------

        available_options = await cls._get_step_options(
            db=db,
            client_id=flow_session.client_id,
            step=step,
        )

        await cls._validate_answer(
            step=step,
            answer=answer,
            allowed_options=available_options,
        )

        collected_data = dict(
            flow_session.collected_data or {}
        )

        collected_data[step.field_name] = answer
        step_history = list(
            flow_session.step_history or []
        )

        step_history.append(
            {
                "step_number": step.step_number,
                "field_name": step.field_name,
                "question_key": step.question_key,
                "answer": answer,
            }
        )

        next_step_number = current_index + 1

        await FlowSessionService.update_flow_session(
            db=db,
            flow_session=flow_session,
            current_step=next_step_number,
            collected_data=collected_data,
            step_history=step_history,
        )

        if next_step_number >= template.total_steps:
            completion = await cls.complete_flow(
                db=db,
                flow_session=flow_session,
            )

            return FlowAnswerResult(
                response=FlowResponse(
                    message=completion.completion_message,
                    current_step=template.total_steps,
                    total_steps=template.total_steps,
                    flow_completed=True,
                    trigger_lead_capture=completion.trigger_lead_capture,
                    flow_session_id=flow_session.id,
                ),
                collected_data=collected_data,
            )

        next_step = cls._build_flow_step(
            template.steps[next_step_number]
        )

        options = await cls._get_step_options(
            db=db,
            client_id=flow_session.client_id,
            step=next_step,
        )

        return FlowAnswerResult(
            response=FlowResponse(
                message=_fsm_text(
                    next_step.question_key,
                    flow_session.detected_language or "en",
                ),
                current_step=next_step_number + 1,
                total_steps=template.total_steps,
                options=options,
                flow_session_id=flow_session.id,
                field_name=next_step.field_name,
            ),
            collected_data=collected_data,
        )


    @classmethod
    async def complete_flow(
        cls,
        db,
        *,
        flow_session,
    ) -> FlowCompletionResult:
        await FlowSessionService.complete_flow_session(
            db=db,
            flow_session=flow_session,
        )

        template = flow_session.flow_template
        logger.warning(
            "FLOW_COMPLETED",
            extra={
                "flow_name": template.flow_name,
                "flow_session_id": flow_session.id,
            },
        )
        return FlowCompletionResult(
            flow_completed=True,
            trigger_lead_capture=template.auto_trigger_lead_capture,
            collected_data=flow_session.collected_data,
            completion_message=_fsm_text(
                template.completion_message,
                flow_session.detected_language or "en",
            )
        )

    @staticmethod
    async def _validate_answer(
            *,
            step: FlowStep,
            answer: str,
            allowed_options: list[str] | None = None,
    ) -> None:
        if step.required and not answer.strip():
            raise StepRequiredError(
                step.field_name,
            )

        options = allowed_options or []

        if options:
            allowed = {
                str(v).strip().lower()
                for v in options
            }

            if answer.strip().lower() not in allowed:
                logger.warning(
                    "FLOW_INVALID_OPTION",
                    extra={
                        "field_name": step.field_name,
                        "answer": answer,
                        "allowed_options": options,
                    },
                )

                raise FlowValidationError(
                    "Invalid option selected.",
                    field_name=step.field_name,
                )
    @staticmethod
    async def _get_step_options(
            db,
            *,
            client_id: str,
            step: FlowStep,
    ) -> list[str]:
        """
        Resolve options for the current flow step.

        Priority:
        1. Static options defined in template
        2. Dynamic options resolved from DynamicOptionService
        3. Empty list fallback
        """

        if step.options:
            return [
                str(v).strip()
                for v in step.options
                if str(v).strip()
            ]

        if not step.dynamic_source:
            return []

        try:
            return await DynamicOptionService.get_options(
                db=db,
                client_id=client_id,
                source_key=step.dynamic_source,
            )

        except DynamicOptionSourceError:
            logger.warning(
                "Dynamic source missing",
                extra={
                    "source_key": step.dynamic_source,
                    "client_id": client_id,
                },
            )
            return []

        except DynamicOptionResolutionError:
            logger.exception(
                "Dynamic source resolution failed",
                extra={
                    "source_key": step.dynamic_source,
                    "client_id": client_id,
                },
            )
            return []

        except Exception:
            logger.exception(
                "Unexpected dynamic option error",
                extra={
                    "source_key": step.dynamic_source,
                    "client_id": client_id,
                },
            )
            return []