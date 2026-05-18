from typing import Any
from app.services.prompting.constants import INTENT_PROMPT_HINTS
from app.services.prompting import PromptContext, PromptComposer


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
    intent_hint = INTENT_PROMPT_HINTS.get(intent, INTENT_PROMPT_HINTS["general"])
    composer = PromptComposer()
    context = PromptContext(
        client_name=getattr(client, "name", "the client"),
        message=message,
        history=history or [],
        retrieved_chunks=retrieved_chunks or [],
        intent=intent,
        intent_hint=intent_hint,
        fsm_state=fsm_state,
        requirement_context=requirement_context,
        context_data=context_data or {},
    )
    return composer.compose(context)



def _build_retrieval_first_answer(client_name: str, retrieved_chunks: list[Any]) -> str:
    bullets = []
    for chunk in retrieved_chunks[:2]:
        chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
        c = " ".join(str(chunk_text).split())[:220].rstrip()
        if c:
            bullets.append(f"- {c}")

    if not bullets:
        return f"For {client_name}, here’s what I found."

    return f"For {client_name}, here’s what I found:\n" + "\n".join(bullets)

