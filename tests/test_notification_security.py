from types import SimpleNamespace

import pytest

from app.services.notification import _send_webhook


@pytest.mark.asyncio
async def test_send_webhook_rejects_non_https_url():
    delivery = SimpleNamespace(
        id=1,
        client_id="c1",
        lead_id=1,
        session_id=None,
        recipient="http://example.com/hook",
        template_id="lead_captured",
    )

    with pytest.raises(ValueError, match="HTTPS"):
        await _send_webhook(delivery, lead=None)


@pytest.mark.asyncio
async def test_send_webhook_rejects_localhost_url():
    delivery = SimpleNamespace(
        id=1,
        client_id="c1",
        lead_id=1,
        session_id=None,
        recipient="https://localhost/hook",
        template_id="lead_captured",
    )

    with pytest.raises(ValueError, match="localhost"):
        await _send_webhook(delivery, lead=None)
