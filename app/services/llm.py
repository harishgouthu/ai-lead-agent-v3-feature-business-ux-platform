"""LLM service wrapper with resilience and logging."""

from __future__ import annotations

import asyncio

from groq import APIConnectionError, APIStatusError, AsyncGroq
import structlog

from app.agents.prompts import SYSTEM_PROMPT
from app.core.config import get_settings

logger = structlog.get_logger(__name__)


def token_count(text: str) -> int:
    """Approximate token count."""
    return len(text.split())


async def generate_response(prompt: str, fallback_message: str) -> str | None:
    """Generate an LLM response with retries and safe fallback behavior."""
    settings = get_settings()
    if not settings.groq_api_key:
        logger.warning("llm_skipped_missing_api_key")
        return None

    tokens = token_count(prompt)
    logger.info("llm_call", token_count=tokens, model=settings.groq_model)
    if tokens > 6000:
        return None

    client = AsyncGroq(api_key=settings.groq_api_key)
    for attempt in range(3):
        try:
            completion = await client.chat.completions.create(
                model=settings.groq_model,
                temperature=0.2,
                max_tokens=400,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            )
            content = completion.choices[0].message.content if completion.choices else None
            if not content:
                logger.warning("llm_empty_response", attempt=attempt + 1)
                return None
            return content.strip()
        except (APIConnectionError, APIStatusError) as exc:
            logger.warning("llm_call_failed", attempt=attempt + 1, error=str(exc))
            if attempt < 2:
                await asyncio.sleep(1)

    return None


async def complete(prompt: str, fallback_message: str) -> str:
    """Backward-compatible API returning fallback if model fails."""
    response = await generate_response(prompt, fallback_message=fallback_message)
    return response or fallback_message
