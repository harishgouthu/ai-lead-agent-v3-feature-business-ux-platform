from __future__ import annotations

"""
db/session.py — Async SQLAlchemy Engine and Session Management
"""

import logging
import ssl
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.db.models import Base

logger = logging.getLogger(__name__)


# ── SSL / connect args ─────────────────────────────────────────────────────────

# def _build_connect_args() -> dict:
#     """Build driver connect args from DB URL + environment."""
#     settings = get_settings()
#     database_url = settings.database_url
#
#     if not database_url.startswith("postgresql"):
#         return {}
#
#     parsed = urlparse(database_url)
#     hostname = parsed.hostname
#
#     connect_args: dict = {
#         # Disable asyncpg statement cache to avoid stale cached statements
#         # during schema changes/deploys.
#         "statement_cache_size": 0,
#     }
#
#     require_ssl = (
#         settings.environment in {"production", "staging"}
#         or (hostname is not None and hostname not in {"localhost", "127.0.0.1"})
#     )
#
#     if require_ssl:
#         ssl_context = ssl.create_default_context()
#         ssl_context.check_hostname = True
#         ssl_context.verify_mode = ssl.CERT_REQUIRED
#         connect_args["ssl"] = ssl_context
#
#     return connect_args

def _build_connect_args() -> dict:
    """Build driver connect args from DB URL + environment."""
    settings = get_settings()
    database_url = settings.database_url

    # Only apply for PostgreSQL
    if not database_url.startswith("postgresql"):
        return {}

    # Minimal safe config for asyncpg
    return {
        # Disable asyncpg statement cache to avoid stale queries
        "statement_cache_size": 0,
    }
# ── Engine / session factory (lazy) ───────────────────────────────────────────

_engine = None
_AsyncSessionFactory = None


def _create_engine():
    settings = get_settings()
    engine_kwargs = {
        "echo": settings.environment == "development",
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "connect_args": _build_connect_args(),
    }

    # Queue-pool tuning only for non-SQLite drivers.
    if not settings.database_url.startswith("sqlite"):
        engine_kwargs["pool_size"] = int(getattr(settings, "db_pool_size", 10))
        engine_kwargs["max_overflow"] = int(getattr(settings, "db_max_overflow", 20))

    return create_async_engine(settings.database_url, **engine_kwargs)


def _get_engine():
    global _engine
    if _engine is None:
        _engine = _create_engine()
    return _engine


def _get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _AsyncSessionFactory
    if _AsyncSessionFactory is None:
        _AsyncSessionFactory = async_sessionmaker(
            bind=_get_engine(),
            expire_on_commit=False,
            class_=AsyncSession,
        )
    return _AsyncSessionFactory


def AsyncSessionLocal() -> AsyncSession:  # noqa: N802
    """Return a new AsyncSession instance (for workers/scripts)."""
    return _get_session_factory()()


class SessionManager:
    """Manages async DB sessions and engine lifecycle."""

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        """Context manager with auto commit/rollback."""
        factory = _get_session_factory()
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    @asynccontextmanager
    async def connect(self) -> AsyncGenerator[AsyncConnection, None]:
        async with _get_engine().begin() as connection:
            yield connection

    async def close(self) -> None:
        global _engine, _AsyncSessionFactory
        if _engine is not None:
            await _engine.dispose()
            _engine = None
            _AsyncSessionFactory = None
            logger.info("Database engine disposed.")


async def init_db() -> None:
    """Create all tables (dev/test only; use Alembic in production)."""
    async with _get_engine().begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


sessionmanager = SessionManager()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency for DB session per request."""
    factory = _get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
