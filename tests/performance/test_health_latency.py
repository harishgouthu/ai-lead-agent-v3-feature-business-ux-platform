import time

import pytest



@pytest.mark.performance

@pytest.mark.asyncio
async def test_health_endpoint_p95_latency_under_250ms(client):
    latencies_ms = []

    for _ in range(30):
        start = time.perf_counter()
        response = await client.get('/health')
        latencies_ms.append((time.perf_counter() - start) * 1000)
        assert response.status_code == 200

    p95_index = int((len(latencies_ms) - 1) * 0.95)
    p95_ms = sorted(latencies_ms)[p95_index]

    assert p95_ms < 250, f'p95 latency too high: {p95_ms:.2f}ms'
