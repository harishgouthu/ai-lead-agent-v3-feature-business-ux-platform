import hashlib

class TranslationCache:


    def __init__(self, redis_client):
        self.redis = redis_client

    def _key(
        self,
        text: str,
        target_language: str,
    ) -> str:

        raw = f"{text}:{target_language}"

        return (
            "translation:"
            + hashlib.sha256(
                raw.encode()
            ).hexdigest()
        )

    async def get(
        self,
        text: str,
        target_language: str,
    ):

        key = self._key(
            text,
            target_language,
        )

        return await self.redis.get(key)

    async def set(
        self,
        text: str,
        target_language: str,
        value: str,
    ):

        key = self._key(
            text,
            target_language,
        )

        await self.redis.set(
            key,
            value,
            ex=86400 * 30,
        )

