from __future__ import annotations

import asyncio
import logging

from typing import Dict
from typing import List
from typing import Optional, Tuple
from app.services.translations.base import BaseTranslationProvider
from app.services.translations.providers.gemini_provider import GeminiTranslationProvider

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = [
    "en",
    "te",
    "hi",
    "ta",
    "kn",
    "ml",
    "bn",
    "mr",
    "gu",
    "pa",
    ]

class TranslationHelper:
    """
    Central translation helper.

    ```
    Used by:
    - Business Template Seeder
    - Chat Flow Seeder
    - Client Flow Builder
    - Flow Updates

    Generates translations once and stores them.

    Runtime should NEVER call translations.
    Runtime should read stored translations.
    """

    def __init__(
        self,
        provider: BaseTranslationProvider | None = None,
    ):

        self.provider = (
            provider
            or GeminiTranslationProvider()
        )

        self._cache: Dict[
            Tuple[str, Tuple[str, ...]],
            Dict[str, str]
        ] = {}

    async def build_translations(
            self,
            text: str,
            languages: Optional[List[str]] = None,
    ) -> Dict[str, str]:

        text = (text or "").strip()

        if not text:
            return {}

        languages = sorted(
            set(
                languages
                or SUPPORTED_LANGUAGES
            )
        )

        cache_key = (
            text.lower().strip(),
            tuple(sorted(languages))
        )

        if cache_key in self._cache:
            return self._cache[cache_key]

        result: Dict[str, str] = {
            "en": text
        }

        for lang in languages:

            if lang == "en":
                continue

            try:

                translated = await self.provider.translate(
                    text=text,
                    target_language=lang,
                )

                result[lang] = (
                    str(translated).strip()
                    if translated
                    else text
                )

                # Helps avoid Gemini free-tier rate limits
                await asyncio.sleep(15)

            except Exception:

                logger.exception(
                    "translation_failed",
                    extra={
                        "language": lang,
                        "text": text,
                    },
                )

                result[lang] = text

        self._cache[cache_key] = result

        return result

    async def translate_question(
        self,
        question_text: str,
        languages: Optional[List[str]] = None,
    ) -> Dict[str, str]:

        return await self.build_translations(
            text=question_text,
            languages=languages,
        )

    async def translate_option(
        self,
        option_value: str,
        languages: Optional[List[str]] = None,
    ) -> Dict[str, str]:

        return await self.build_translations(
            text=option_value,
            languages=languages,
        )

    async def translate_quick_action(
        self,
        action_text: str,
        languages: Optional[List[str]] = None,
    ) -> Dict[str, str]:

        return await self.build_translations(
            text=action_text,
            languages=languages,
        )

    async def build_option_object(
        self,
        value: str,
        languages: Optional[List[str]] = None,
    ) -> dict:

        return {
            "value": value,
            "translations":
                await self.translate_option(
                    value,
                    languages,
                )
        }

    async def build_quick_action_object(
        self,
        value: str,
        languages: Optional[List[str]] = None,
    ) -> dict:

        return {
            "value": value,
            "translations":
                await self.translate_quick_action(
                    value,
                    languages,
                )
        }

    async def build_question_object(
        self,
        question_text: str,
        languages: Optional[List[str]] = None,
    ) -> dict:

        return {
            "question_text": question_text,
            "question_translations":
                await self.translate_question(
                    question_text,
                    languages,
                )
        }

    async def build_translation_map(
            self,
            text: str,
            languages: Optional[List[str]] = None,
    ) -> Dict[str, str]:

        return await self.build_translations(
            text=text,
            languages=languages,
        )

    async def build_value_object(
            self,
            value: str,
            languages: Optional[List[str]] = None,
    ) -> dict:

        return {
            "value": value,
            "translations":
                await self.build_translation_map(
                    value,
                    languages,
                )
        }