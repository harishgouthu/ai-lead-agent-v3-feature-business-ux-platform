(venv) PS D:\ai-lead-agent> pytest -q
FF........F..............................FF..........................                                                                         [100%]
===================================================================== FAILURES =====================================================================
____________________________________________________ test_service_health_and_readiness_contract ____________________________________________________

client = <httpx.AsyncClient object at 0x00000183427C2710>

    @pytest.mark.e2e
    
    @pytest.mark.asyncio
    async def test_service_health_and_readiness_contract(client):
        health = await client.get('/health')
        ready = await client.get('/ready')
    
>       assert health.status_code == 200
E       assert 400 == 200
E        +  where 400 = <Response [400 Bad Request]>.status_code

tests\e2e\test_service_readiness_flow.py:12: AssertionError
--------------------------------------------------------------- Captured stdout call ---------------------------------------------------------------
{"method": "GET", "path": "/health", "status_code": 400, "duration_ms": 1, "event": "request", "request_id": "bd13e877-fa84-4244-ab79-a853ba95c566", "level": "info", "timestamp": "2026-03-03T06:25:18.863244Z"}
HTTP Request: GET http://test/health "HTTP/1.1 400 Bad Request"
{"method": "GET", "path": "/ready", "status_code": 400, "duration_ms": 0, "event": "request", "request_id": "aba5827c-03e6-4e16-bc64-7afe622cbdf9", "level": "info", "timestamp": "2026-03-03T06:25:18.868243Z"}
HTTP Request: GET http://test/ready "HTTP/1.1 400 Bad Request"
---------------------------------------------------------------- Captured log call -----------------------------------------------------------------
INFO     app.main:main.py:112 {"method": "GET", "path": "/health", "status_code": 400, "duration_ms": 1, "event": "request", "request_id": "bd13e877-fa84-4244-ab79-a853ba95c566", "level": "info", "timestamp": "2026-03-03T06:25:18.863244Z"}
INFO     httpx:_client.py:1740 HTTP Request: GET http://test/health "HTTP/1.1 400 Bad Request"
INFO     app.main:main.py:112 {"method": "GET", "path": "/ready", "status_code": 400, "duration_ms": 0, "event": "request", "request_id": "aba5827c-03e6-4e16-bc64-7afe622cbdf9", "level": "info", "timestamp": "2026-03-03T06:25:18.868243Z"}
INFO     httpx:_client.py:1740 HTTP Request: GET http://test/ready "HTTP/1.1 400 Bad Request"
___________________________________________________ test_health_endpoint_p95_latency_under_250ms ___________________________________________________

client = <httpx.AsyncClient object at 0x00000183427AAB50>

    @pytest.mark.performance
    
    @pytest.mark.asyncio
    async def test_health_endpoint_p95_latency_under_250ms(client):
        latencies_ms = []
    
        for _ in range(30):
            start = time.perf_counter()
            response = await client.get('/health')
            latencies_ms.append((time.perf_counter() - start) * 1000)
>           assert response.status_code == 200
E           assert 400 == 200
E            +  where 400 = <Response [400 Bad Request]>.status_code

tests\performance\test_health_latency.py:17: AssertionError
--------------------------------------------------------------- Captured stdout call ---------------------------------------------------------------
{"method": "GET", "path": "/health", "status_code": 400, "duration_ms": 1, "event": "request", "request_id": "633c5273-90bf-4efa-b81c-64abea9b4a05", "level": "info", "timestamp": "2026-03-03T06:25:19.194401Z"}
HTTP Request: GET http://test/health "HTTP/1.1 400 Bad Request"
---------------------------------------------------------------- Captured log call -----------------------------------------------------------------
INFO     app.main:main.py:112 {"method": "GET", "path": "/health", "status_code": 400, "duration_ms": 1, "event": "request", "request_id": "633c5273-90bf-4efa-b81c-64abea9b4a05", "level": "info", "timestamp": "2026-03-03T06:25:19.194401Z"}
INFO     httpx:_client.py:1740 HTTP Request: GET http://test/health "HTTP/1.1 400 Bad Request"
___________________________________________________________________ test_health ____________________________________________________________________

client = <httpx.AsyncClient object at 0x00000183429A0DD0>

    @pytest.mark.asyncio
    async def test_health(client):
        resp = await client.get('/health')
>       assert resp.status_code == 200
E       assert 400 == 200
E        +  where 400 = <Response [400 Bad Request]>.status_code

tests\test_chat.py:7: AssertionError
--------------------------------------------------------------- Captured stdout call ---------------------------------------------------------------
{"method": "GET", "path": "/health", "status_code": 400, "duration_ms": 2, "event": "request", "request_id": "1a51bd1a-a8d0-43f9-a894-c8331b559470", "level": "info", "timestamp": "2026-03-03T06:25:22.154778Z"}
HTTP Request: GET http://test/health "HTTP/1.1 400 Bad Request"
---------------------------------------------------------------- Captured log call -----------------------------------------------------------------
INFO     app.main:main.py:112 {"method": "GET", "path": "/health", "status_code": 400, "duration_ms": 2, "event": "request", "request_id": "1a51bd1a-a8d0-43f9-a894-c8331b559470", "level": "info", "timestamp": "2026-03-03T06:25:22.154778Z"}
INFO     httpx:_client.py:1740 HTTP Request: GET http://test/health "HTTP/1.1 400 Bad Request"
______________________________________________________ test_health_includes_security_headers _______________________________________________________

client = <httpx.AsyncClient object at 0x0000018342ACAB50>

    @pytest.mark.asyncio
    async def test_health_includes_security_headers(client):
        resp = await client.get('/health')
>       assert resp.status_code == 200
E       assert 400 == 200
E        +  where 400 = <Response [400 Bad Request]>.status_code

tests\test_main_middleware.py:7: AssertionError
--------------------------------------------------------------- Captured stdout call ---------------------------------------------------------------
{"method": "GET", "path": "/health", "status_code": 400, "duration_ms": 1, "event": "request", "request_id": "b356a4aa-1f60-47e8-84c3-63ea248f4711", "level": "info", "timestamp": "2026-03-03T06:25:22.862686Z"}
HTTP Request: GET http://test/health "HTTP/1.1 400 Bad Request"
---------------------------------------------------------------- Captured log call -----------------------------------------------------------------
INFO     app.main:main.py:112 {"method": "GET", "path": "/health", "status_code": 400, "duration_ms": 1, "event": "request", "request_id": "b356a4aa-1f60-47e8-84c3-63ea248f4711", "level": "info", "timestamp": "2026-03-03T06:25:22.862686Z"}
INFO     httpx:_client.py:1740 HTTP Request: GET http://test/health "HTTP/1.1 400 Bad Request"
________________________________________________________ test_ready_endpoint_reports_ready _________________________________________________________

client = <httpx.AsyncClient object at 0x0000018342AC5410>

    @pytest.mark.asyncio
    async def test_ready_endpoint_reports_ready(client):
        resp = await client.get('/ready')
>       assert resp.status_code in (200, 503)
E       assert 400 in (200, 503)
E        +  where 400 = <Response [400 Bad Request]>.status_code

tests\test_main_middleware.py:16: AssertionError
--------------------------------------------------------------- Captured stdout call ---------------------------------------------------------------
{"method": "GET", "path": "/ready", "status_code": 400, "duration_ms": 4, "event": "request", "request_id": "c94b60e7-85b4-4797-aeab-5aa5e0c935bb", "level": "info", "timestamp": "2026-03-03T06:25:22.895267Z"}
HTTP Request: GET http://test/ready "HTTP/1.1 400 Bad Request"
---------------------------------------------------------------- Captured log call -----------------------------------------------------------------
INFO     app.main:main.py:112 {"method": "GET", "path": "/ready", "status_code": 400, "duration_ms": 4, "event": "request", "request_id": "c94b60e7-85b4-4797-aeab-5aa5e0c935bb", "level": "info", "timestamp": "2026-03-03T06:25:22.895267Z"}
INFO     httpx:_client.py:1740 HTTP Request: GET http://test/ready "HTTP/1.1 400 Bad Request"
================================================================= warnings summary =================================================================
<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyObject has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type swigvarlink has no __module__ attribute

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
============================================================= short test summary info ==============================================================
FAILED tests/e2e/test_service_readiness_flow.py::test_service_health_and_readiness_contract - assert 400 == 200
FAILED tests/performance/test_health_latency.py::test_health_endpoint_p95_latency_under_250ms - assert 400 == 200
FAILED tests/test_chat.py::test_health - assert 400 == 200
FAILED tests/test_main_middleware.py::test_health_includes_security_headers - assert 400 == 200
FAILED tests/test_main_middleware.py::test_ready_endpoint_reports_ready - assert 400 in (200, 503)
5 failed, 64 passed, 3 warnings in 7.18s
(venv) PS D:\ai-lead-agent> 