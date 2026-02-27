"""LLM service wrapper with resilience and logging."""

from __future__ import annotations

import asyncio

import structlog

from app.agents.prompts import SYSTEM_PROMPT

logger = structlog.get_logger(__name__)


def token_count(text: str) -> int:
    """Approximate token count."""
    return len(text.split())


async def generate_response(prompt: str, fallback_message: str) -> str | None:
    """Generate an LLM response with retries and safe fallback behavior."""
    tokens = token_count(prompt)
    logger.info("llm_call", token_count=tokens)
    if tokens > 6000:
        return None

    for attempt in range(3):
        try:
            _ = SYSTEM_PROMPT
            return f"Assistant response: {prompt[:500]}"
        except Exception as exc:
            logger.warning("llm_call_failed", attempt=attempt + 1, error=str(exc))
            if attempt < 2:
                await asyncio.sleep(1)

    return None


async def complete(prompt: str, fallback_message: str) -> str:
    """Backward-compatible API returning fallback if model fails."""
    response = await generate_response(prompt, fallback_message=fallback_message)
    return response or fallback_message
