import pytest


@pytest.mark.asyncio
async def test_health_includes_security_headers(client):
    resp = await client.get('/health')
    assert resp.status_code == 200
    assert resp.headers['x-content-type-options'] == 'nosniff'
    assert resp.headers['x-frame-options'] == 'DENY'
    assert resp.headers['referrer-policy'] == 'strict-origin-when-cross-origin'


@pytest.mark.asyncio
async def test_ready_endpoint_reports_ready(client):
    resp = await client.get('/ready')
    assert resp.status_code in (200, 503)
    if resp.status_code == 200:
        assert resp.json() == {'status': 'ready'}
    else:
        body = resp.json()
        assert body['code'] == 'NOT_READY'


@pytest.mark.asyncio
async def test_metrics_endpoint_exposes_request_counters(client):
    resp = await client.get('/metrics')
    assert resp.status_code == 200
    assert "app_requests_total" in resp.text
    assert "app_requests_errors_total" in resp.text


@pytest.mark.asyncio
async def test_health_includes_extended_security_headers(client):
    resp = await client.get('/health')
    assert resp.status_code == 200
    assert resp.headers['x-permitted-cross-domain-policies'] == 'none'
    assert resp.headers['cross-origin-opener-policy'] == 'same-origin'
    assert resp.headers['cross-origin-resource-policy'] == 'same-origin'


import pytest

@pytest.mark.asyncio
async def test_request_size_guard_rejects_too_large_payload(client):
    resp = await client.post(
        '/api/v1/webhooks/whatsapp',
        content=b'a' * (1024 * 1024 + 1),
        headers={
            'content-length': str(1024 * 1024 + 1),
            'content-type': 'application/json'
        },
    )
    assert resp.status_code == 413