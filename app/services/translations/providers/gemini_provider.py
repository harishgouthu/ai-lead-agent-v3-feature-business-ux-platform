from __future__ import annotations

import asyncio
import logging

from google import genai

from app.core.config import get_settings
from app.services.translations.base import (
BaseTranslationProvider,
)
from app.services.translations.prompts import (
TRANSLATION_SYSTEM_PROMPT,
LANGUAGE_NAMES,
)

logger = logging.getLogger(__name__)

class GeminiTranslationProvider(
    BaseTranslationProvider
    ):
    """
    Production Gemini Translation Provider.

    ```
    Used by:
    - Business Template Seeder
    - Chat Flow Seeder
    - Client Flow Builder
    - Flow Updates

    Notes:
    - One-time translation generation
    - Results stored in DB
    - No runtime translation required
    """

    def __init__(self):

        settings = get_settings()

        self.client = genai.Client(
            api_key=settings.gemini_intent_api_key
        )

        self.model = getattr(
            settings,
            "GEMINI_TRANSLATION_MODEL",
            "gemini-2.5-flash",
        )
        self._semaphore = asyncio.Semaphore(1)

    async def translate(
            self,
            text: str,
            target_language: str,
            source_language: str = "en",
    ) -> str:

        text = (text or "").strip()

        if not text:
            return ""

        language_name = LANGUAGE_NAMES.get(
            target_language,
            target_language,
        )

        prompt = f"""
    Target Language: {language_name}

    Translate the text exactly.

    Rules:

    * Preserve meaning
    * Preserve placeholders
    * Preserve numbers
    * Preserve brand names
    * Preserve formatting
    * Return only translated text

    Text:
    {text}
    """

        try:

            async with self._semaphore:

                response = await asyncio.to_thread(
                    self.client.models.generate_content,
                    model=self.model,
                    contents=[
                        TRANSLATION_SYSTEM_PROMPT,
                        prompt,
                    ],
                )

            translated = (
                    getattr(response, "text", "")
                    or ""
            ).strip()

            if not translated:
                logger.warning(
                    "empty_translation_response",
                    extra={
                        "language": target_language,
                        "text": text,
                    },
                )

                return text

            return translated

        except Exception as exc:

            error_text = str(exc)

            if (
                    "RESOURCE_EXHAUSTED" in error_text
                    or "429" in error_text
            ):

                logger.warning(
                    "translation_rate_limited",
                    extra={
                        "language": target_language,
                        "text": text,
                    },
                )

                # Gemini free-tier cooldown
                await asyncio.sleep(60)

                try:

                    async with self._semaphore:

                        response = await asyncio.to_thread(
                            self.client.models.generate_content,
                            model=self.model,
                            contents=[
                                TRANSLATION_SYSTEM_PROMPT,
                                prompt,
                            ],
                        )

                    translated = (
                            getattr(response, "text", "")
                            or ""
                    ).strip()

                    return translated or text

                except Exception:

                    logger.exception(
                        "translation_retry_failed",
                        extra={
                            "language": target_language,
                            "text": text,
                        },
                    )

                    return text

            logger.exception(
                "translation_failed",
                extra={
                    "language": target_language,
                    "text": text,
                },
            )

            return text

    async def translate_batch(
        self,
        texts: list[str],
        target_language: str,
        source_language: str = "en",
    ) -> list[str]:

        if not texts:
            return []

        tasks = [
            self.translate(
                text=text,
                target_language=target_language,
                source_language=source_language,
            )
            for text in texts
        ]

        return await asyncio.gather(
            *tasks,
            return_exceptions=False,
        )

