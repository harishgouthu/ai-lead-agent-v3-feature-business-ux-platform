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

    def compose(self, context: PromptContext) -> str:
        history_text = "\n".join(context.history[-5:]) if context.history else "No prior conversation."
        chunks_text = self._format_chunks(context.retrieved_chunks)
        safe_message = sanitize_text(str(context.message or ""), max_len=2000)

        module_blocks = [
            self.language.build(context),
            self.sales.build(context),
            self.fsm.build(context),
            self.retrieval.build(context),
            self.safety.build(context),
            self.formatting.build(context),
            self.style.build(context),
            self.memory.build(context),
        ]

        module_text = "\n\n".join(module_blocks)

        return f"""
        You are an AI assistant for {context.client_name}.

        {module_text}

        Instruction: {context.intent_hint}

        ===== CONTEXT =====
        {chunks_text}

        ===== HISTORY =====
        {history_text}

        ===== USER MESSAGE =====
        {safe_message}

        ===== FINAL ANSWER =====
        """

    @staticmethod
    def _format_chunks(chunks: list[object]) -> str:
        formatted: list[str] = []
        for chunk in chunks[:6]:
            text = str(chunk.get("text", "")).strip() if isinstance(chunk, dict) else str(chunk).strip()
            if text:
                formatted.append(text[:500])
        return "\n\n".join(formatted) if formatted else "No relevant data found."


__all__ = ["PromptComposer", "PromptContext"]
