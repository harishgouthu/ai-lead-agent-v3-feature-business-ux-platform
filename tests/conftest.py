from pathlib import Path
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from asgi_lifespan import LifespanManager
from app.main import app


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Auto-tag tests so CI can run production-grade suites by category."""

    for item in items:
        path = Path(str(item.fspath)).as_posix()

        if '/e2e/' in path or 'end_to_end' in item.name:
            item.add_marker(pytest.mark.e2e)
        elif '/performance/' in path or '/load/' in path:
            item.add_marker(pytest.mark.performance)
        elif '/routers/' in path or 'api' in path or 'endpoint' in item.name:
            item.add_marker(pytest.mark.functional)
        else:
            item.add_marker(pytest.mark.unit)










@pytest_asyncio.fixture
async def client() -> AsyncClient:
    async with LifespanManager(app, startup_timeout=60, shutdown_timeout=60):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as ac:
            yield ac