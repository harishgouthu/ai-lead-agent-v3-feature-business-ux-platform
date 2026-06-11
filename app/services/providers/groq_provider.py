



from __future__ import annotations

from app.services.llm import token_count
from app.core.encryption import decrypt_token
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





# ── LLM call with retry ────────────────────────────────────────────────────────

_MAX_ATTEMPTS = 3
_MAX_PROMPT_TOKENS = 6000
_MAX_RESPONSE_TOKENS = 512
_TEMPERATURE = 0.2
_BASE_BACKOFF_SECONDS = 1.0
_LLM_REQUEST_TIMEOUT_SECONDS = 20

async def generate_response(
    *,
    client,
    prompt: str,
) -> str | None:
    """
    Call Groq LLM with exponential backoff retry.
    """

    settings = get_settings()

    llm_settings = (
        getattr(client, "llm_settings", None)
        or {}
    )

    model = llm_settings.get(
        "model",
        settings.groq_model,
    )

    use_client_key = llm_settings.get(
        "use_client_key",
        False,
    )

    provider = llm_settings.get(
        "provider",
        "platform",
    )

    #
    # Platform AI
    #
    if provider == "platform":

        api_key = settings.groq_api_key

    #
    # Client-owned Groq
    #
    elif provider == "groq":

        encrypted_key = llm_settings.get(
            "encrypted_api_key"
        )

        if not encrypted_key:
            raise ValueError(
                "Client Groq API key missing."
            )

        try:
            api_key = decrypt_token(
                encrypted_key
            )

        except Exception as exc:
            logger.exception(
                "groq_api_key_decrypt_failed",
                extra={
                    "client_id": str(
                        getattr(client, "id", "")
                    ),
                },
            )

            raise ValueError(
                "Unable to decrypt client Groq API key."
            ) from exc

    #
    # Safety
    #
    else:
        raise ValueError(
            f"Unsupported provider: {provider}"
        )

    if not api_key:
        logger.warning(
            "groq_api_key_missing"
        )
        return None
    if not prompt or not prompt.strip():
        logger.warning(
            "groq_empty_prompt"
        )
        return None
    prompt_tokens = token_count(prompt)

    if prompt_tokens > _MAX_PROMPT_TOKENS:
        logger.warning(
            "llm_prompt_exceeds_limit tokens=%d limit=%d",
            prompt_tokens,
            _MAX_PROMPT_TOKENS,
        )
        return None

    groq_client = AsyncGroq(
        api_key=api_key
    )

    last_error: Exception | None = None

    for attempt in range(1, _MAX_ATTEMPTS + 1):

        logger.info(
            "groq_provider_request",
            extra={
                "client_id": str(
                    getattr(client, "id", "")
                ),
                "provider": provider,
                "model": model,
                "use_client_key": use_client_key,
                "attempt": attempt,
            },
        )

        started = time.perf_counter()

        try:
            completion = await asyncio.wait_for(
                groq_client.chat.completions.create(
                    model=model,
                    temperature=_TEMPERATURE,
                    max_tokens=_MAX_RESPONSE_TOKENS,
                    messages=[
                        {
                            "role": "user",
                            "content": prompt,
                        },
                    ],
                ),
                timeout=_LLM_REQUEST_TIMEOUT_SECONDS,
            )

            latency_ms = int(
                (
                    time.perf_counter()
                    - started
                )
                * 1000
            )

            content = (
                completion.choices[0]
                .message.content
                if completion.choices
                else None
            )

            if not content or not content.strip():
                logger.warning(
                    "groq_empty_response "
                    "attempt=%d model=%s latency_ms=%d",
                    attempt,
                    model,
                    latency_ms,
                )
                return None

            logger.info(
                "groq_success "
                "attempt=%d model=%s "
                "prompt_tokens=%d latency_ms=%d",
                attempt,
                model,
                prompt_tokens,
                latency_ms,
            )

            return content.strip()

        except APIConnectionError as exc:
            last_error = exc

            logger.warning(
                "groq_connection_error "
                "attempt=%d/%d error=%s",
                attempt,
                _MAX_ATTEMPTS,
                exc,
            )

        except APIStatusError as exc:
            last_error = exc

            if (
                exc.status_code
                and 400 <= exc.status_code < 500
            ):
                logger.error(
                    "groq_non_retryable_error "
                    "status=%d error=%s",
                    exc.status_code,
                    exc,
                )
                return None

            logger.warning(
                "groq_api_error "
                "attempt=%d/%d status=%s error=%s",
                attempt,
                _MAX_ATTEMPTS,
                getattr(
                    exc,
                    "status_code",
                    "unknown",
                ),
                exc,
            )

        except asyncio.TimeoutError as exc:
            last_error = exc

            logger.warning(
                "groq_timeout "
                "attempt=%d/%d timeout=%ss",
                attempt,
                _MAX_ATTEMPTS,
                _LLM_REQUEST_TIMEOUT_SECONDS,
            )

        except Exception as exc:
            last_error = exc

            logger.exception(
                "groq_unexpected_error",
                extra={
                    "client_id": str(
                        getattr(client, "id", "")
                    ),
                    "model": model,
                },
            )

        if attempt < _MAX_ATTEMPTS:
            backoff = (
                _BASE_BACKOFF_SECONDS
                * (2 ** (attempt - 1))
            )

            logger.debug(
                "groq_backoff %.1fs",
                backoff,
            )

            await asyncio.sleep(backoff)

    logger.error(
        "groq_failed_after_retries "
        "attempts=%d last_error=%s",
        _MAX_ATTEMPTS,
        last_error,
    )

    return None


# ── Public API ─────────────────────────────────────────────────────────────────

async def complete(*, client, prompt: str, fallback_message: str) -> str:
    """
    Main entry point for LLM completion.
    Always returns a string — uses fallback_message if model call fails.
    Called by orchestrator after prompt is built.
    """
    response = await generate_response(client=client, prompt=prompt)
    if response is None:
        logger.info("LLM falling back to client fallback_message.")
    return response or fallback_message


