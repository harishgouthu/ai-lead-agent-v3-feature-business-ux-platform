from __future__ import annotations


class ConversationMemoryCompressor:
    def compress(self, history: list[str], max_turns: int = 12) -> list[str]:
        if len(history) <= max_turns:
            return history
        head = history[:2]
        tail = history[-(max_turns - 3):]
        summary = "[Summary] Prior context compressed to preserve key intent/topic continuity."
        return [*head, summary, *tail]
