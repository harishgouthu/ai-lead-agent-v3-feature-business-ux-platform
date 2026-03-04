import pytest

from app.services import llm


class _Settings:
    def __init__(self, key: str):
        self.groq_api_key = key
        self.groq_model = "llama-3.1-8b-instant"


@pytest.mark.asyncio
async def test_generate_response_returns_none_when_api_key_missing(monkeypatch):
    monkeypatch.setattr(llm, "_groq_client", None)
    monkeypatch.setattr(llm, "get_settings", lambda: _Settings(""))

    result = await llm.generate_response("hello", fallback_message="fallback")

    assert result is None


@pytest.mark.asyncio
async def test_generate_response_uses_groq_and_returns_content(monkeypatch):
    class _Completions:
        async def create(self, **kwargs):
            self.kwargs = kwargs

            class _Msg:
                content = "Real answer"

            class _Choice:
                message = _Msg()

            class _Resp:
                choices = [_Choice()]

            return _Resp()

    class _Chat:
        def __init__(self):
            self.completions = _Completions()

    class _Client:
        def __init__(self, api_key: str):
            self.api_key = api_key
            self.chat = _Chat()

    monkeypatch.setattr(llm, "_groq_client", None)
    monkeypatch.setattr(llm, "get_settings", lambda: _Settings("gsk_test"))
    monkeypatch.setattr(llm, "AsyncGroq", _Client)

    result = await llm.generate_response("context prompt", fallback_message="fallback")

    assert result == "Real answer"


@pytest.mark.asyncio
async def test_generate_response_returns_none_on_empty_choice(monkeypatch):
    class _Completions:
        async def create(self, **kwargs):
            class _Msg:
                content = None

            class _Choice:
                message = _Msg()

            class _Resp:
                choices = [_Choice()]

            return _Resp()

    class _Chat:
        def __init__(self):
            self.completions = _Completions()

    class _Client:
        def __init__(self, api_key: str):
            self.chat = _Chat()

    monkeypatch.setattr(llm, "_groq_client", None)
    monkeypatch.setattr(llm, "get_settings", lambda: _Settings("gsk_test"))
    monkeypatch.setattr(llm, "AsyncGroq", _Client)

    result = await llm.generate_response("prompt", fallback_message="fallback")

    assert result is None
