from __future__ import annotations

import logging
from dataclasses import dataclass

from app.services.llm import complete
from app.services.prompting.builders import (
    _build_retrieval_first_answer,
    _build_prompt,
)
logger = logging.getLogger(__name__)

@dataclass(slots=True)
class ResponsePipelineResult:

    assistant_text: str

    llm_skipped: bool

    weak_retrieval: bool


class ResponsePipeline:

    async def run(
        self,
        **kwargs,
    ) -> ResponsePipelineResult:

        weak_retrieval = bool(
            kwargs.get(
                "weak_retrieval",
                False,
            )
        )

        assistant_text = str(
            kwargs.get(
                "assistant_text",
                "",
            )
        )

        final_intent = str(
            kwargs.get(
                "final_intent",
                "",
            )
        )

        retrieved_chunks = (
            kwargs.get(
                "retrieved_chunks",
                [],
            )
        )

        empty_result_response = kwargs.get(
            "empty_result_response",
            "",
        )

        context_data = kwargs.get(
            "context_data",
            {},
        )

        client = kwargs.get(
            "client",
        )

        client_name = str(
            kwargs.get(
                "client_name",
                "",
            )
        )

        formatted_history = kwargs.get(
            "formatted_history",
            [],
        )

        clean_message = str(
            kwargs.get(
                "clean_message",
                "",
            )
        )

        requirement_context = str(
            kwargs.get(
                "requirement_context",
                "",
            )
        )

        fsm_state = kwargs.get(
            "fsm_state",
        )

        llm_skipped = False

        if (
            final_intent == "contact"
            and not retrieved_chunks
        ):

            assistant_text = str(
                empty_result_response
            )

            llm_skipped = True

        cta_prompt = str(
            context_data.get(
                "soft_cta_prompt_text",
                "",
            )
        ).strip()

        if (
            not assistant_text
            and context_data.get(
                "awaiting_soft_cta_consent"
            )
        ):

            assistant_text = (
                f"{cta_prompt or 'Would you like our team to contact you with tailored pricing/options details?'} "
                "Reply YES if you'd like that, or NO to continue here."
            )

            llm_skipped = True

        if (
            not assistant_text
            and retrieved_chunks
            and not weak_retrieval
        ):

            base_answer = (
                _build_retrieval_first_answer(
                    client_name,
                    retrieved_chunks,
                )
            )

            prompt = _build_prompt(
                client,
                base_answer,
                history=formatted_history,
                retrieved_chunks=[],
                intent=final_intent,
                fsm_state=None,
                requirement_context="",
                context_data=context_data,
            )

            try:

                assistant_text = await complete(
                    prompt,
                    fallback_message=base_answer,
                )

            except Exception:

                logger.exception(
                    "llm_rewrite_failed"
                )

                assistant_text = (
                    base_answer
                )

            llm_skipped = False

        return ResponsePipelineResult(
            assistant_text=assistant_text,
            llm_skipped=llm_skipped,
            weak_retrieval=weak_retrieval,
        )
