from __future__ import annotations

from app.services.chat_helpers import sanitize_text

from .formatting import FormattingPromptModule
from .fsm import FSMPromptModule
from .language import LanguagePromptModule
from .memory import MemoryPromptModule
from .retrieval import RetrievalPromptModule
from .safety import SafetyPromptModule
from .sales import SalesPromptModule
from .style import StylePromptModule
from .types import PromptContext

import time


class PromptComposer:

    def __init__(self) -> None:

        self.language = LanguagePromptModule()
        self.retrieval = RetrievalPromptModule()
        self.sales = SalesPromptModule()
        self.fsm = FSMPromptModule()
        self.safety = SafetyPromptModule()
        self.formatting = FormattingPromptModule()
        self.style = StylePromptModule()
        self.memory = MemoryPromptModule()

    def compose(
        self,
        context: PromptContext,
    ) -> str:

        # ---------------------------------------------------------
        # SAFE HISTORY
        # ---------------------------------------------------------

        if context.history:

            history_text = "\n".join(
                sanitize_text(
                    str(item),
                    max_len=500,
                )
                for item in context.history[-5:]
            )

        else:

            history_text = (
                "No prior conversation."
            )

        # ---------------------------------------------------------
        # SAFE RETRIEVAL CHUNKS
        # ---------------------------------------------------------

        chunks_text = self._format_chunks(
            context.retrieved_chunks
        )

        # ---------------------------------------------------------
        # SAFE USER MESSAGE
        # ---------------------------------------------------------

        safe_message = sanitize_text(
            str(context.message or ""),
            max_len=2000,
        )

        # ---------------------------------------------------------
        # FSM STATE NORMALIZATION
        # ---------------------------------------------------------

        normalized_fsm_state = str(
            getattr(
                context.fsm_state,
                "value",
                context.fsm_state,
            )
            or ""
        ).strip().lower()

        fsm_active = (
            normalized_fsm_state in {
                "collecting",
                "confirming",
                "paused",
            }
        )

        # ---------------------------------------------------------
        # MODULE COMPOSITION
        # ---------------------------------------------------------

        module_blocks = [

            # LANGUAGE
            self.language.build(context),

            # SALES
            (
                ""
                if fsm_active
                else self.sales.build(context)
            ),

            # FSM
            self.fsm.build(context),

            # RETRIEVAL
            (
                ""
                if normalized_fsm_state in {
                    "collecting",
                    "confirming",
                }
                else self.retrieval.build(context)
            ),

            # SAFETY
            self.safety.build(context),

            # FORMATTING
            self.formatting.build(context),

            # STYLE
            self.style.build(context),

            # MEMORY
            self.memory.build(context),
        ]

        module_text = "\n\n".join(
            block.strip()
            for block in module_blocks
            if block and block.strip()
        )

        # ---------------------------------------------------------
        # STRICT ORCHESTRATION RULES
        # ---------------------------------------------------------

        orchestration_rules = """
IMPORTANT RESPONSE RULES:
- Answer directly and factually.
- Never pretend the user shared information unless explicitly present in conversation history.
- Never invent conversational continuity.
- Never hallucinate user research or findings.
- Do not say:
  - "thank you for sharing"
  - "based on the information you've provided"
  - "you researched"
  - "you found"
  unless explicitly true from history.
- If retrieval context exists, present it directly as assistant knowledge.
- During active FSM collection, keep replies short and task-focused.
- Avoid sales filler and marketing-style narration during FSM collection.
"""

        # ---------------------------------------------------------
        # FINAL PROMPT
        # ---------------------------------------------------------

        return f"""
You are an AI assistant for {context.client_name}.

{module_text}

Instruction:
{context.intent_hint}

{orchestration_rules}

===== CONTEXT =====
{chunks_text}

===== HISTORY =====
{history_text}

===== USER MESSAGE =====
{safe_message}

===== FINAL ANSWER =====
"""

    @staticmethod
    def _format_chunks(
            chunks: list[object],
    ) -> str:

        formatted: list[str] = []

        for chunk in chunks[:6]:

            # -------------------------------------------------
            # DICT FORMAT
            # -------------------------------------------------

            if isinstance(chunk, dict):

                text = str(
                    chunk.get("text", "")
                ).strip()

            # -------------------------------------------------
            # PYDANTIC / ORM OBJECT FORMAT
            # -------------------------------------------------

            else:

                text = str(
                    getattr(
                        chunk,
                        "content",
                        "",
                    )
                ).strip()

            # -------------------------------------------------
            # EMPTY SAFETY
            # -------------------------------------------------

            if not text:
                continue

            # -------------------------------------------------
            # SANITIZATION
            # -------------------------------------------------

            cleaned = sanitize_text(
                text,
                max_len=500,
            )

            if cleaned:
                formatted.append(cleaned)

        # -------------------------------------------------
        # FINAL OUTPUT
        # -------------------------------------------------

        return (
            "\n\n".join(formatted)
            if formatted
            else "No relevant data found."
        )

__all__ = [
    "PromptComposer",
    "PromptContext",
]