from __future__ import annotations

import logging
from typing import Any

from app.services.providers import (
    groq_provider,
    gemini_provider,
    openai_provider,
)

logger = logging.getLogger(__name__)

SUPPORTED_PROVIDERS = frozenset(
    {
        "platform",
        "groq",
        "gemini",
        "openai",
    }
)


class LLMRouter:
    """
    Central provider routing layer.

    Responsibilities:
      - Select provider from client configuration
      - Validate configuration
      - Log provider usage
      - Prevent bad configs from breaking chat
      - Fallback safely when possible
    """

    async def complete(
        self,
        *,
        client: Any,
        prompt: str,
        fallback_message: str = "",
    ) -> str:

        if not prompt or not prompt.strip():
            logger.warning(
                "llm_router_empty_prompt",
                extra={
                    "client_id": getattr(client, "id", None),
                },
            )
            return fallback_message

        settings = (
            getattr(client, "llm_settings", None)
            or {}
        )

        provider = str(
            settings.get(
                "provider",
                "platform",
            )
        ).strip().lower()

        model = settings.get("model")

        if provider not in SUPPORTED_PROVIDERS:
            logger.warning(
                "llm_router_invalid_provider",
                extra={
                    "client_id": getattr(client, "id", None),
                    "provider": provider,
                },
            )
            provider = "platform"

        logger.info(
            "llm_provider_selected",
            extra={
                "client_id": getattr(client, "id", None),
                "provider": provider,
                "model": model,
            },
        )

        try:

            # Platform AI (your managed provider)
            if provider == "platform":
                return await groq_provider.complete(
                    client=client,
                    prompt=prompt,
                    fallback_message=fallback_message,
                )

            # Client-owned Groq
            if provider == "groq":
                return await groq_provider.complete(
                    client=client,
                    prompt=prompt,
                    fallback_message=fallback_message,
                )

            # Client-owned Gemini
            if provider == "gemini":
                return await gemini_provider.complete(
                    client=client,
                    prompt=prompt,
                    fallback_message=fallback_message,
                )

            # Client-owned OpenAI
            if provider == "openai":
                return await openai_provider.complete(
                    client=client,
                    prompt=prompt,
                    fallback_message=fallback_message,
                )

        except Exception:
            logger.exception(
                "llm_provider_failed",
                extra={
                    "client_id": getattr(client, "id", None),
                    "provider": provider,
                    "model": model,
                },
            )

        logger.error(
            "llm_provider_execution_failed",
            extra={
                "client_id": getattr(client, "id", None),
                "provider": provider,
                "model": model,
            },
        )

        return fallback_message



llm_router = LLMRouter()