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
    def _build_flow_step(
            raw_step: dict,
    ) -> FlowStep:

        return FlowStep(
            step_number=raw_step["step_number"],

            field_name=raw_step.get(
                "field_name"
            ),

            step_type=raw_step.get(
                "step_type",
                "question",
            ),

            question_key=raw_step.get(
                "question_key"
            ),

            question_text=raw_step.get(
                "question_text"
            ),

            question_translations=raw_step.get(
                "question_translations",
                {},
            ),

            required=raw_step.get(
                "required",
                True,
            ),

            options=raw_step.get(
                "options",
                [],
            ),

            retrieval_config=raw_step.get(
                "retrieval_config",
                {},
            ),

            retrieval_result_key=raw_step.get(
                "retrieval_result_key"
            ),

            message_key=raw_step.get(
                "message_key"
            ),

            fallback_key = raw_step.get(
                "fallback_key"
            ),

            input_type=raw_step.get(
                "input_type"
            ),

            dynamic_source=raw_step.get(
                "dynamic_source"
            ),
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
            language=language,
        )

        logger.warning(
            "FLOW_FIRST_STEP",
            extra={
                "flow_name": flow_template.flow_name,
                "field_name": first_step.field_name,
                "question_key": first_step.question_key,
                "step_type": first_step.step_type,
                "options": options,
            },
        )

        return FlowResponse(
            message=cls._get_question_text(
                first_step,
                language,
            ),

            current_step=1,

            total_steps=flow_template.total_steps,

            options=options,

            flow_session_id=flow_session.id,

            field_name=first_step.field_name,

            step_type=first_step.step_type,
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
                    trigger_lead_capture=(
                        completion.trigger_lead_capture
                    ),
                    flow_session_id=flow_session.id,
                    step_type="completion",
                ),
                collected_data=(
                    flow_session.collected_data
                ),
            )
        logger.warning(
            "FLOW_CURRENT_STEP_DEBUG",
            extra={
                "current_index": current_index,
                "total_steps": template.total_steps,
                "raw_step": template.steps[current_index],
            },
        )
        step = cls._build_flow_step(
            template.steps[current_index]
        )

        logger.warning(
            "FLOW_STEP_DEBUG",
            extra={
                "flow_session_id": str(flow_session.id),
                "current_index": current_index,
                "step_number": step.step_number,
                "step_type": step.step_type,
                "field_name": step.field_name,
                "current_step": flow_session.current_step,
            },
        )
        # --------------------------------------------------
        # Retrieval Step
        # --------------------------------------------------
        logger.warning(
            "FLOW_STEP_TYPE_CHECK",
            extra={
                "step_type": step.step_type,
                "step_number": step.step_number,
                "field_name": step.field_name,
            },
        )
        if step.step_type == "retrieval":
            return await cls._process_retrieval_step(
                db=db,
                flow_session=flow_session,
                step=step,
            )

        # --------------------------------------------------
        # Resolve options before validation
        # --------------------------------------------------

        available_options = await cls._get_step_options(
            db=db,
            client_id=flow_session.client_id,
            step=step,
            language=(
                    flow_session.detected_language
                    or "en"
            ),
        )
        resolved_answer = answer

        for option in available_options:

            label = (
                option.get("label", "")
                .strip()
                .lower()
            )

            value = option.get(
                "value",
                ""
            ).strip()

            if (
                    answer.strip().lower()
                    == label
            ):
                resolved_answer = value
                break
        # --------------------------------------------------
        # Validate Question Answer
        # --------------------------------------------------

        if step.step_type == "question":
            await cls._validate_answer(
                step=step,
                answer=resolved_answer,
                allowed_options=[
                    option["value"]
                    for option in available_options
                ],
            )

        collected_data = dict(
            flow_session.collected_data or {}
        )

        # --------------------------------------------------
        # Store Answer
        # --------------------------------------------------

        if (
                step.step_type == "question"
                and step.field_name
        ):
            collected_data[
                step.field_name
            ] = resolved_answer

        step_history = list(
            flow_session.step_history or []
        )

        step_history.append(
            {
                "step_number":
                    step.step_number,

                "step_type":
                    step.step_type,

                "field_name":
                    step.field_name,

                "question_key":
                    step.question_key,

                "answer":
                    (
                        answer
                        if step.step_type
                           == "question"
                        else None
                    ),
            }
        )

        next_step_number = (
                current_index + 1
        )

        await FlowSessionService.update_flow_session(
            db=db,
            flow_session=flow_session,
            current_step=next_step_number,
            collected_data=collected_data,
            step_history=step_history,
        )

        # --------------------------------------------------
        # Flow Complete
        # --------------------------------------------------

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
                    trigger_lead_capture=(
                        completion.trigger_lead_capture
                    ),
                    flow_session_id=flow_session.id,
                    step_type="completion",
                ),
                collected_data=collected_data,
            )

        next_step = cls._build_flow_step(
            template.steps[next_step_number]
        )

        # --------------------------------------------------
        # Auto Execute Retrieval Step
        # --------------------------------------------------
        logger.warning(
            "FLOW_NEXT_STEP_DEBUG",
            extra={
                "next_step_number": next_step.step_number,
                "next_step_type": next_step.step_type,
                "next_field_name": next_step.field_name,
            },
        )
        if next_step.step_type == "retrieval":
            logger.warning(
                "RETRIEVAL_DEBUG_BEFORE_CALL",
                extra={
                    "current_index": current_index,
                    "next_step_number": next_step_number,
                    "flow_session_current_step": flow_session.current_step,
                    "template_total_steps": template.total_steps,
                    "next_step_field": next_step.field_name,
                },
            )
            return await cls._process_retrieval_step(
                db=db,
                flow_session=flow_session,
                step=next_step,
            )

        options = await cls._get_step_options(
            db=db,
            client_id=flow_session.client_id,
            step=next_step,
            language=(
                    flow_session.detected_language
                    or "en"
            ),
        )

        return FlowAnswerResult(
            response=FlowResponse(
                message=cls._get_question_text(
                    next_step,
                    flow_session.detected_language
                    or "en",
                ),

                current_step=(
                        next_step_number + 1
                ),

                total_steps=(
                    template.total_steps
                ),

                options=options,

                flow_session_id=(
                    flow_session.id
                ),

                field_name=(
                    next_step.field_name
                ),

                step_type=(
                    next_step.step_type
                ),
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
        """
        Validate user answer for a flow step.

        Notes:
        - Retrieval steps require no validation.
        - Message steps require no validation.
        - Confirmation steps may reuse option validation.
        - Question steps support:
            - required checks
            - option validation
        """

        # --------------------------------------------------
        # Non-Question Steps
        # --------------------------------------------------

        if step.step_type in {
            "retrieval",
            "message",
        }:
            return

        answer = (
                answer or ""
        ).strip()

        # --------------------------------------------------
        # Required Validation
        # --------------------------------------------------

        if step.required and not answer:
            raise StepRequiredError(
                step.field_name,
            )

        # --------------------------------------------------
        # Option Validation
        # --------------------------------------------------

        options = allowed_options or []

        if options:

            allowed = {
                str(v).strip().lower()
                for v in options
                if str(v).strip()
            }

            if answer.lower() not in allowed:
                logger.warning(
                    "FLOW_INVALID_OPTION",
                    extra={
                        "field_name":
                            step.field_name,

                        "step_type":
                            step.step_type,

                        "answer":
                            answer,

                        "allowed_options":
                            options,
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
            language: str = "en",
    ) -> list[dict]:
        """
        Resolve options for the current flow step.

        Priority:
        1. Static options defined in template
        2. Dynamic options resolved from DynamicOptionService
        3. Empty list fallback
        """

        if step.options:

            resolved_options = []

            for option in step.options:

                if isinstance(option, dict):

                    value = (
                            option.get("value")
                            or ""
                    )

                    translations = (
                        option.get(
                            "translations",
                            {},
                        )
                    )

                    label = (
                            translations.get(
                                language
                            )
                            or translations.get(
                        "en"
                    )
                            or value
                    )

                    resolved_options.append(
                        {
                            "value": value,
                            "label": label,
                        }
                    )

                elif option:

                    value = str(option).strip()

                    resolved_options.append(
                        {
                            "value": value,
                            "label": value,
                        }
                    )

            return resolved_options

        if not step.dynamic_source:
            return []

        try:

            dynamic_options = (
                await DynamicOptionService.get_options(
                    db=db,
                    client_id=client_id,
                    source_key=step.dynamic_source,
                )
            )

            return [
                {
                    "value": str(v).strip(),
                    "label": str(v).strip(),
                }
                for v in dynamic_options
                if str(v).strip()
            ]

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

    @staticmethod
    def _get_question_text(
            step: FlowStep,
            language: str,
    ) -> str:
        """
        Resolve question text for the current step.

        Priority:
        1. question_translations
        2. question_text
        3. FSM question_key
        4. Empty string
        """

        if step.question_translations:
            return (
                    step.question_translations.get(
                        language
                    )
                    or step.question_translations.get(
                "en"
            )
                    or step.question_text
                    or ""
            )

        if step.question_text:
            return step.question_text

        if step.question_key:
            return _fsm_text(
                step.question_key,
                language,
            )

        return ""

    @staticmethod
    def _get_quick_actions(
            quick_actions: list[dict],
            language: str,
    ) -> list[dict]:

        result = []

        for action in quick_actions or []:
            value = action.get(
                "value",
                "",
            )

            translations = action.get(
                "translations",
                {},
            )

            label = (
                    translations.get(language)
                    or translations.get("en")
                    or value
            )

            result.append(
                {
                    "value": value,
                    "label": label,
                }
            )

        return result

    @classmethod
    async def _process_retrieval_step(
            cls,
            db,
            *,
            flow_session,
            step: FlowStep,
    ) -> FlowAnswerResult:

        # ADD THIS AT THE VERY TOP
        logger.warning(
            "RETRIEVAL_DEBUG_ENTRY",
            extra={
                "flow_session_current_step": flow_session.current_step,
                "flow_session_total_steps": flow_session.total_steps,
                "template_total_steps": flow_session.flow_template.total_steps,
                "step_number": step.step_number,
                "step_field_name": step.field_name,
                "collected_data_keys": list(
                    (flow_session.collected_data or {}).keys()
                ),
            },
        )
        from app.services import retrieve_with_trace, RetrievalRequest
        template = flow_session.flow_template

        retrieval_config = (
                step.retrieval_config or {}
        )

        query_template = (
                retrieval_config.get(
                    "query_template"
                )
                or ""
        )

        collected_data = dict(
            flow_session.collected_data or {}
        )

        # --------------------------------------------------
        # Build Query
        # --------------------------------------------------

        try:

            query = query_template.format(
                **collected_data
            ).strip()

        except Exception:

            logger.exception(
                "FLOW_RETRIEVAL_QUERY_BUILD_FAILED",
                extra={
                    "flow_session_id":
                        flow_session.id,
                    "flow_name":
                        template.flow_name,
                    "query_template":
                        query_template,
                },
            )

            query = ""

        if not query:
            query = " ".join(
                str(v)
                for v in collected_data.values()
                if (
                        v
                        and not isinstance(v, dict)
                )
            )

        logger.info(
            "FLOW_RETRIEVAL_STARTED",
            extra={
                "flow_session_id":
                    flow_session.id,
                "flow_name":
                    template.flow_name,
                "query":
                    query,
            },
        )

        # --------------------------------------------------
        # Execute Retrieval
        # --------------------------------------------------

        retrieval_result = None

        try:

            request = RetrievalRequest(
                query=query,

                client_id=str(
                    flow_session.client_id
                ),

                session_id=str(
                    flow_session.session_id
                ),

                message_id=None,

                intent=(
                        retrieval_config.get(
                            "intent"
                        )
                        or "general"
                ),

                fsm_state=None,

                requirement_context=None,

                content_type=(
                    retrieval_config.get(
                        "content_type"
                    )
                ),

                top_k=int(
                    retrieval_config.get(
                        "top_k",
                        5,
                    )
                ),
            )
            logger.warning(
                "FLOW_RETRIEVAL_REQUEST",
                extra={
                    "query": query,
                    "intent": request.intent,
                    "content_type": request.content_type,
                    "top_k": request.top_k,
                    "flow_name": template.flow_name,
                    "step_number": step.step_number,
                },
            )
            retrieval_result = (
                await retrieve_with_trace(
                    db=db,
                    request=request,
                )
            )
            logger.warning(
                "FLOW_RETRIEVAL_RESULT",
                extra={
                    "query": query,
                    "trace_id": (
                        retrieval_result.trace_id
                        if retrieval_result
                        else None
                    ),
                    "chunk_count": (
                        len(retrieval_result.chunks)
                        if retrieval_result
                        else 0
                    ),
                    "scores": (
                        retrieval_result.scores
                        if retrieval_result
                        else []
                    ),
                },
            )

        except Exception:

            logger.exception(
                "FLOW_RETRIEVAL_FAILED",
                extra={
                    "flow_session_id":
                        flow_session.id,
                    "flow_name":
                        template.flow_name,
                    "query":
                        query,
                },
            )

        # --------------------------------------------------
        # Store Retrieval Metadata
        # --------------------------------------------------

        result_key = (
                step.retrieval_result_key
                or step.field_name
                or f"retrieval_{step.step_number}"
        )

        if retrieval_result:

            collected_data[result_key] = {

                "trace_id":
                    retrieval_result.trace_id,

                "retrieval_ms":
                    retrieval_result.retrieval_ms,

                "result_count":
                    len(
                        retrieval_result.chunks
                    ),

                "chunk_ids": [
                    chunk.id
                    for chunk in (
                        retrieval_result.chunks
                    )
                ],

                "top_results": [
                    {
                        "id": chunk.id,
                        "title": (
                            chunk.section_title
                        ),
                        "content": (
                            chunk.content[:200]
                        ),
                    }
                    for chunk in (
                        retrieval_result.chunks[:3]
                    )
                ],
            }

        else:

            collected_data[result_key] = {
                "trace_id": None,
                "retrieval_ms": None,
                "result_count": 0,
                "chunk_ids": [],
                "top_results": [],
            }
        logger.warning(
            "FLOW_RETRIEVAL_STORED",
            extra={
                "result_key": result_key,
                "result_count": (
                    len(retrieval_result.chunks)
                    if retrieval_result
                    else 0
                ),
            },
        )
        # --------------------------------------------------
        # Advance Session
        # --------------------------------------------------

        next_step_number = (
                flow_session.current_step + 1
        )

        await FlowSessionService.update_flow_session(
            db=db,
            flow_session=flow_session,
            current_step=next_step_number,
            collected_data=collected_data,
        )

        # --------------------------------------------------
        # Flow Complete
        # --------------------------------------------------

        if next_step_number >= template.total_steps:
            completion = await cls.complete_flow(
                db=db,
                flow_session=flow_session,
            )

            return FlowAnswerResult(
                response=FlowResponse(
                    message=(
                        completion
                        .completion_message
                    ),
                    current_step=(
                        template.total_steps
                    ),
                    total_steps=(
                        template.total_steps
                    ),
                    flow_completed=True,
                    trigger_lead_capture=(
                        completion
                        .trigger_lead_capture
                    ),
                    flow_session_id=(
                        flow_session.id
                    ),
                    step_type="completion",
                ),
                collected_data=collected_data,
            )

        # --------------------------------------------------
        # Next Step
        # --------------------------------------------------
        logger.warning(
            "FLOW_RETRIEVAL_NEXT_STEP",
            extra={
                "current_step": flow_session.current_step,
                "next_step_number": next_step_number,
                "template_total_steps": template.total_steps,
            },
        )
        next_step = cls._build_flow_step(
            template.steps[
                next_step_number
            ]
        )
        logger.warning(
            "FLOW_RETRIEVAL_NEXT_STEP_BUILT",
            extra={
                "step_number": next_step.step_number,
                "step_type": next_step.step_type,
                "field_name": next_step.field_name,
            },
        )
        options = await cls._get_step_options(
            db=db,
            client_id=flow_session.client_id,
            step=next_step,
            language=(
                    flow_session.detected_language
                    or "en"
            ),
        )
        # -----------------------------------------
        # Build Retrieval Summary
        # -----------------------------------------

        retrieval_summary = ""

        top_results = (
            collected_data
            .get(result_key, {})
            .get("top_results", [])
        )

        if top_results:

            retrieval_summary = (
                f"I found {len(top_results)} relevant results.\n\n"
            )

            for idx, result in enumerate(
                    top_results,
                    start=1,
            ):

                title = (
                        result.get("title")
                        or ""
                ).strip()

                content = (
                        result.get("content")
                        or ""
                ).replace("\n", " ").strip()

                if title:
                    retrieval_summary += (
                        f"{idx}. {title}\n"
                        f"   {content[:100]}\n\n"
                    )
                else:
                    retrieval_summary += (
                        f"{idx}. {content[:120]}\n\n"
                    )
        return FlowAnswerResult(
            response=FlowResponse(
                message=(
                        retrieval_summary
                        + cls._get_question_text(
                    next_step,
                    flow_session.detected_language
                    or "en",
                )
                ),

                current_step=(
                        next_step_number + 1
                ),

                total_steps=(
                    template.total_steps
                ),

                options=options,

                flow_session_id=(
                    flow_session.id
                ),

                field_name=(
                    next_step.field_name
                ),

                step_type=(
                    next_step.step_type
                ),

                metadata={
                    "retrieval_trace_id": (
                        retrieval_result.trace_id
                        if retrieval_result
                        else None
                    ),

                    "retrieval_ms": (
                        retrieval_result.retrieval_ms
                        if retrieval_result
                        else None
                    ),

                    "retrieval_count": (
                        len(retrieval_result.chunks)
                        if retrieval_result
                        else 0
                    ),

                    "retrieved_chunk_ids": (
                        [
                            chunk.id
                            for chunk in retrieval_result.chunks
                        ]
                        if retrieval_result
                        else []
                    ),
                },
            ),
            collected_data=collected_data,
        )