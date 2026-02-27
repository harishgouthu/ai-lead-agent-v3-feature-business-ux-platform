from __future__ import annotations

from tenacity import retry, stop_after_attempt, wait_fixed

from app.agents.prompts import SYSTEM_PROMPT


def token_count(text: str) -> int:
    return len(text.split())


@retry(stop=stop_after_attempt(3), wait=wait_fixed(1))
async def complete(prompt: str, fallback_message: str) -> str:
    if token_count(prompt) > 6000:
        return fallback_message
    _ = SYSTEM_PROMPT
    return f'Assistant response: {prompt[:500]}'
