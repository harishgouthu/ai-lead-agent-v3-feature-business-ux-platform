import pytest

from app.routers import chat
from app.services.document_store import document_store


@pytest.mark.asyncio
async def test_document_store_sanitizes_filename():
    path = await document_store.save("tenant-a", "../../evil.txt", b"x")
    assert path.name.startswith("evil")
    assert path.name.endswith(".txt")
    assert ".." not in str(path)


@pytest.mark.asyncio
async def test_rate_limit_uses_config_with_local_fallback(monkeypatch):
    class DummyRedis:
        @staticmethod
        def from_url(*args, **kwargs):
            raise RuntimeError("redis unavailable")

    class DummySettings:
        redis_url = "redis://localhost:6379/0"
        rate_limit_per_minute = 2

    monkeypatch.setattr(chat, "Redis", DummyRedis)
    monkeypatch.setattr(chat, "get_settings", lambda: DummySettings())

    assert await chat._is_rate_limited("tenant-1") is False
    assert await chat._is_rate_limited("tenant-1") is False
    assert await chat._is_rate_limited("tenant-1") is True
