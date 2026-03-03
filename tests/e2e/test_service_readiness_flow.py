import pytest



@pytest.mark.e2e

@pytest.mark.asyncio
async def test_service_health_and_readiness_contract(client):
    health = await client.get('/health')
    ready = await client.get('/ready')

    assert health.status_code == 200
    assert ready.status_code in (200, 503)
    assert health.json()['status'] == 'ok'
