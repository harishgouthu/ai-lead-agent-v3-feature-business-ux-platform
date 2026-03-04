# """LLM service wrapper with resilience and logging."""
#
# from __future__ import annotations
#
# import asyncio
#
# from groq import APIConnectionError, APIStatusError, AsyncGroq
# import structlog
#
# from app.agents.prompts import SYSTEM_PROMPT
# from app.core.config import get_settings
#
# logger = structlog.get_logger(__name__)
#
#
# def token_count(text: str) -> int:
#     """Approximate token count."""
#     return len(text.split())
#
#
# async def generate_response(prompt: str, fallback_message: str) -> str | None:
#     """Generate an LLM response with retries and safe fallback behavior."""
#     settings = get_settings()
#     if not settings.groq_api_key:
#         logger.warning("llm_skipped_missing_api_key")
#         return None
#
#     tokens = token_count(prompt)
#     logger.info("llm_call", token_count=tokens, model=settings.groq_model)
#     if tokens > 6000:
#         return None
#
#     client = AsyncGroq(api_key=settings.groq_api_key)
#     for attempt in range(3):
#         try:
#             completion = await client.chat.completions.create(
#                 model=settings.groq_model,
#                 temperature=0.2,
#                 max_tokens=400,
#                 messages=[
#                     {"role": "system", "content": SYSTEM_PROMPT},
#                     {"role": "user", "content": prompt},
#                 ],
#             )
#             content = completion.choices[0].message.content if completion.choices else None
#             if not content:
#                 logger.warning("llm_empty_response", attempt=attempt + 1)
#                 return None
#             return content.strip()
#         except (APIConnectionError, APIStatusError) as exc:
#             logger.warning("llm_call_failed", attempt=attempt + 1, error=str(exc))
#             if attempt < 2:
#                 await asyncio.sleep(1)
#
#     return None
#
#
# async def complete(prompt: str, fallback_message: str) -> str:
#     """Backward-compatible API returning fallback if model fails."""
#     response = await generate_response(prompt, fallback_message=fallback_message)
#     return response or fallback_message










from __future__ import annotations

"""
llm.py — LLM Service Wrapper (Groq)

Provides:
  complete(prompt, fallback_message) — main entry point used by orchestrator
  token_count(text)                  — approximate token estimator

Design decisions:
  - Shared AsyncGroq client via module-level singleton (not recreated per request)
  - Exponential backoff on transient errors (1s → 2s → 4s)
  - Token limit guard prevents oversized prompts hitting the API
  - structlog replaced with standard logging (consistent with rest of codebase)
  - SYSTEM_PROMPT not injected here — orchestrator already builds full prompt
    with system config, history, and RAG chunks. Injecting it again would
    duplicate system instructions and waste tokens.
  - Returns fallback_message (never None) so callers always get a safe response
"""

import asyncio
import logging
import time

from groq import APIConnectionError, APIStatusError, AsyncGroq

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# ── Shared client singleton ────────────────────────────────────────────────────
# Created once at module load. AsyncGroq manages its own connection pool.
# Avoids TCP handshake overhead on every chat message.

_groq_client: AsyncGroq | None = None


def _get_client() -> AsyncGroq:
    global _groq_client
    if _groq_client is None:
        settings = get_settings()
        _groq_client = AsyncGroq(api_key=settings.groq_api_key)
    return _groq_client


# ── Token estimation ───────────────────────────────────────────────────────────

def token_count(text: str) -> int:
    """
    Approximate token count using whitespace split.
    Accurate enough for budget tracking — not for exact billing.
    For precise counts use tiktoken, but it adds a dependency and CPU overhead.
    Rule of thumb: 1 token ≈ 0.75 words in English.
    """
    return len(text.split())


# ── LLM call with retry ────────────────────────────────────────────────────────

_MAX_ATTEMPTS = 3
_MAX_PROMPT_TOKENS = 6000
_MAX_RESPONSE_TOKENS = 512
_TEMPERATURE = 0.2
_BASE_BACKOFF_SECONDS = 1.0


async def generate_response(prompt: str, fallback_message: str) -> str | None:
    """
    Call Groq LLM with exponential backoff retry.

    Returns:
      str  — model response on success
      None — on all failure cases (caller uses fallback_message)

    Failure cases:
      - GROQ_API_KEY not configured
      - Prompt exceeds token limit
      - All retry attempts exhausted
      - Empty response from model
    """
    settings = get_settings()

    if not settings.groq_api_key:
        logger.warning("LLM call skipped — GROQ_API_KEY not configured.")
        return None

    prompt_tokens = token_count(prompt)
    if prompt_tokens > _MAX_PROMPT_TOKENS:
        logger.warning(
            "LLM prompt exceeds token limit — skipping: tokens=%d limit=%d",
            prompt_tokens, _MAX_PROMPT_TOKENS,
        )
        return None

    client = _get_client()
    last_error: Exception | None = None

    for attempt in range(1, _MAX_ATTEMPTS + 1):
        started = time.perf_counter()
        try:
            completion = await client.chat.completions.create(
                model=settings.groq_model,
                temperature=_TEMPERATURE,
                max_tokens=_MAX_RESPONSE_TOKENS,
                messages=[
                    # Prompt already contains system config + history + RAG chunks
                    # built by orchestrator._build_prompt — no extra system message needed
                    {"role": "user", "content": prompt},
                ],
            )

            latency_ms = int((time.perf_counter() - started) * 1000)
            content = (
                completion.choices[0].message.content
                if completion.choices
                else None
            )

            if not content or not content.strip():
                logger.warning(
                    "LLM returned empty response: attempt=%d model=%s latency_ms=%d",
                    attempt, settings.groq_model, latency_ms,
                )
                return None

            logger.info(
                "LLM call successful: attempt=%d model=%s "
                "prompt_tokens=%d latency_ms=%d",
                attempt, settings.groq_model, prompt_tokens, latency_ms,
            )
            return content.strip()

        except APIConnectionError as exc:
            last_error = exc
            logger.warning(
                "LLM connection error (retrying): attempt=%d/%d error=%s",
                attempt, _MAX_ATTEMPTS, exc,
            )

        except APIStatusError as exc:
            last_error = exc
            # 4xx errors (bad request, auth) are not retryable
            if exc.status_code and 400 <= exc.status_code < 500:
                logger.error(
                    "LLM non-retryable API error: status=%d error=%s",
                    exc.status_code, exc,
                )
                return None

            logger.warning(
                "LLM API error (retrying): attempt=%d/%d status=%s error=%s",
                attempt, _MAX_ATTEMPTS,
                getattr(exc, "status_code", "unknown"), exc,
            )

        if attempt < _MAX_ATTEMPTS:
            backoff = _BASE_BACKOFF_SECONDS * (2 ** (attempt - 1))  # 1s, 2s, 4s
            logger.debug("LLM backoff: sleeping %.1fs before retry", backoff)
            await asyncio.sleep(backoff)

    logger.error(
        "LLM call failed after %d attempts. last_error=%s",
        _MAX_ATTEMPTS, last_error,
    )
    return None


# ── Public API ─────────────────────────────────────────────────────────────────

async def complete(prompt: str, fallback_message: str) -> str:
    """
    Main entry point for LLM completion.
    Always returns a string — uses fallback_message if model call fails.
    Called by orchestrator after prompt is built.
    """
    response = await generate_response(prompt, fallback_message=fallback_message)
    if response is None:
        logger.info("LLM falling back to client fallback_message.")
    return response or fallback_message