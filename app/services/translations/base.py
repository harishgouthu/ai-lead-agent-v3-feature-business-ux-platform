from abc import ABC, abstractmethod

class BaseTranslationProvider(ABC):
    """
    Contract for all translation providers.

    ```
    Future Providers:
    - GeminiTranslationProvider
    - OpenAITranslationProvider
    - AzureTranslationProvider
    - GoogleTranslateProvider
    """

    @abstractmethod
    async def translate(
        self,
        text: str,
        target_language: str,
        source_language: str = "en",
    ) -> str:
        """
        Translate text from source_language
        to target_language.
        """
        raise NotImplementedError

    @abstractmethod
    async def translate_batch(
        self,
        texts: list[str],
        target_language: str,
        source_language: str = "en",
    ) -> list[str]:
        """
        Batch translation support.
        """
        raise NotImplementedError
