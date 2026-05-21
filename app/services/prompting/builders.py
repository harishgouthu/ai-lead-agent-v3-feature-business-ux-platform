from typing import Any

from app.services.prompting.constants import (
    INTENT_PROMPT_HINTS,
)

from app.services.prompting import (
    PromptContext,
    PromptComposer,
)


def _build_prompt(
    client,
    message,
    history,
    retrieved_chunks,
    intent,
    fsm_state=None,
    requirement_context: str | None = None,
    context_data: dict | None = None,
):

    intent_hint = INTENT_PROMPT_HINTS.get(
        intent,
        INTENT_PROMPT_HINTS["general"],
    )

    context_data = context_data or {}

    # ---------------------------------------------------------
    # FSM SAFETY PROMPTING
    # ---------------------------------------------------------

    orchestration_rules: list[str] = [

        (
            "Never claim the user provided "
            "information unless explicitly "
            "present in conversation history."
        ),

        (
            "Do not say phrases like "
            "'thank you for sharing', "
            "'based on the information you provided', "
            "'you researched', "
            "or similar assumptive wording."
        ),

        (
            "If information comes from retrieval, "
            "present it directly as assistant knowledge."
        ),
    ]

    if fsm_state in {
        "collecting",
        "confirming",
        "paused",
    }:

        orchestration_rules.extend(
            [
                (
                    "During active lead collection, "
                    "respond minimally and directly."
                ),

                (
                    "Do not generate sales narratives "
                    "or marketing filler."
                ),

                (
                    "Do not invent conversational continuity."
                ),
            ]
        )

    composer = PromptComposer()

    context = PromptContext(
        client_name=getattr(
            client,
            "name",
            "the client",
        ),
        message=message,
        history=history or [],
        retrieved_chunks=retrieved_chunks or [],
        intent=intent,
        intent_hint=intent_hint,
        fsm_state=fsm_state,
        requirement_context=requirement_context,
        context_data={
            **context_data,
            "orchestration_rules": orchestration_rules,
        },
    )

    return composer.compose(context)


def _build_retrieval_first_answer(
    client_name: str,
    retrieved_chunks: list[Any],
) -> str:
    """
    Safe retrieval-first formatter.

    FIXES:
    ✔ supports dict chunks
    ✔ supports Pydantic/ORM chunks
    ✔ prevents DocumentChunkResponse(...) leakage
    ✔ preserves real retrieval text
    ✔ safer formatting
    """

    bullets: list[str] = []

    for chunk in retrieved_chunks[:2]:

        # -------------------------------------------------
        # DICT FORMAT
        # -------------------------------------------------

        if isinstance(chunk, dict):

            chunk_text = str(
                chunk.get("text", "")
            ).strip()

        # -------------------------------------------------
        # PYDANTIC / ORM OBJECT FORMAT
        # -------------------------------------------------

        else:

            chunk_text = str(
                getattr(
                    chunk,
                    "content",
                    "",
                )
            ).strip()

        # -------------------------------------------------
        # CLEANING
        # -------------------------------------------------

        cleaned = " ".join(
            chunk_text.split()
        )[:220].rstrip()

        if cleaned:
            bullets.append(f"- {cleaned}")

    # -------------------------------------------------
    # FALLBACK
    # -------------------------------------------------

    if not bullets:

        return (
            f"Here are the available details "
            f"for {client_name}."
        )

    # -------------------------------------------------
    # FINAL RESPONSE
    # -------------------------------------------------

    return (
        f"Here are the available details "
        f"for {client_name}:\n"
        + "\n".join(bullets)
    )