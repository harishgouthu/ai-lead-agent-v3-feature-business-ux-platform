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
