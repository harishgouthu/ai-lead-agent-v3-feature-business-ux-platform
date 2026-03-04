# from __future__ import annotations
#
# import ssl
# from collections.abc import AsyncGenerator
# from contextlib import asynccontextmanager
#
# from sqlalchemy.ext.asyncio import (
#     AsyncConnection,
#     AsyncSession,
#     async_sessionmaker,
#     create_async_engine,
# )
#
# from app.core.config import get_settings
# from app.db.models import Base
#
# settings = get_settings()
#
#
# # ── SSL context ───────────────────────────────────────────────────────────────
# def _build_connect_args() -> dict:
#     """
#     Build connect_args based on database type.
#
#     PostgreSQL:
#         - SSL verification
#         - Disable asyncpg statement cache (prevents schema cache errors)
#
#     SQLite:
#         - No extra args
#     """
#     if "postgresql" in settings.database_url:
#         ctx = ssl.create_default_context()
#         ctx.verify_mode = ssl.CERT_REQUIRED
#         ctx.check_hostname = True
#
#         return {
#             "ssl": ctx,
#             # Disable asyncpg's prepared statement cache.
#             # This avoids `InvalidCachedStatementError` after schema changes.
#             "prepared_statement_cache_size": 0,
#         }
#
#     return {}
#
# # ── engine ────────────────────────────────────────────────────────────────────
# engine = create_async_engine(
#     settings.database_url,
#     echo=settings.environment == "development",  # SQL logs in dev only
#     future=True,
#     pool_pre_ping=True,      # verify connection before using from pool
#     pool_recycle=300,        # recycle connections every 5 minutes
#     connect_args=_build_connect_args(),
# )
#
# # ── session factory ───────────────────────────────────────────────────────────
# AsyncSessionLocal = async_sessionmaker(
#     bind=engine,
#     expire_on_commit=False,
#     class_=AsyncSession,
# )
#
#
# # ── session manager ───────────────────────────────────────────────────────────
# class SessionManager:
#     """
#     Manages async DB sessions and engine lifecycle.
#     Used by main.py lifespan for startup/shutdown.
#     """
#
#     @asynccontextmanager
#     async def session(self) -> AsyncGenerator[AsyncSession, None]:
#         """
#         Context manager for DB sessions with auto commit/rollback.
#         Usage:
#             async with sessionmanager.session() as session:
#                 ...
#         """
#         async with AsyncSessionLocal() as session:
#             try:
#                 yield session
#                 await session.commit()
#             except Exception:
#                 await session.rollback()
#                 raise
#
#     @asynccontextmanager
#     async def connect(self) -> AsyncGenerator[AsyncConnection, None]:
#         """
#         Context manager for raw DB connections.
#         Used for DDL operations like create_all.
#         """
#         async with engine.begin() as connection:
#             yield connection
#
#     async def close(self) -> None:
#         """
#         Dispose engine on shutdown.
#         Called by main.py lifespan on app shutdown.
#         """
#         await engine.dispose()
#
#
# async def init_db() -> None:
#     """Create all database tables if they do not exist."""
#     async with engine.begin() as connection:
#         await connection.run_sync(Base.metadata.create_all)
#
#
#
# # ── singleton instance used by main.py ───────────────────────────────────────
# sessionmanager = SessionManager()
#
#
# # ── FastAPI dependency ────────────────────────────────────────────────────────
# async def get_db() -> AsyncGenerator[AsyncSession, None]:
#     """
#     FastAPI dependency for route handlers.
#     Usage:
#         async def my_route(db: AsyncSession = Depends(get_db)):
#     """
#     async with AsyncSessionLocal() as session:
#         try:
#             yield session
#         except Exception:
#             await session.rollback()
#             raise





from __future__ import annotations

"""
db/session.py — Async SQLAlchemy Engine and Session Management

Provides:
  engine            — Shared async SQLAlchemy engine
  AsyncSessionLocal — Session factory for background workers
  sessionmanager    — SessionManager for lifespan management in main.py
  get_db()          — FastAPI dependency for route handlers
  init_db()         — Creates tables (development/testing only — use Alembic in production)

SSL behaviour:
  PostgreSQL in production: SSL required (CERT_REQUIRED + check_hostname)
  PostgreSQL in development: SSL disabled (local connections don't have SSL)
  SQLite: No SSL args

Pool configuration:
  Tunable via settings (pool_size, max_overflow).
  pool_pre_ping=True — validates connections before use (handles dropped connections).
  pool_recycle=300   — recycles connections every 5 minutes (prevents stale connections).
"""

import logging
import ssl
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.db.models import Base

logger = logging.getLogger(__name__)


# ── SSL context ────────────────────────────────────────────────────────────────

import ssl
from urllib.parse import urlparse


def _build_connect_args() -> dict:
    """
    Build driver-level connect_args based on database URL and environment.

    PostgreSQL production:
      - SSL with CERT_REQUIRED + hostname validation
      - Prepared statement cache disabled (prevents InvalidCachedStatementError)

    PostgreSQL development:
      - SSL disabled for localhost
      - Prepared statement cache disabled for consistency

    SQLite:
      - No extra args needed
    """
    settings = get_settings()
    database_url = settings.database_url

    # SQLite → no connect args
    if not database_url.startswith("postgresql"):
        return {}

    parsed = urlparse(database_url)
    hostname = parsed.hostname

    # Always disable prepared statement cache for asyncpg stability
    base_args = {
        "statement_cache_size": 0
    }

    # Hosted / production DB → enforce SSL
    if settings.environment in {"production", "staging"}:
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = True
        ssl_context.verify_mode = ssl.CERT_REQUIRED

        return {
            **base_args,
            "ssl": ssl_context,
        }

    # If hostname is not localhost → likely hosted DB
    if hostname and hostname not in {"localhost", "127.0.0.1"}:
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = True
        ssl_context.verify_mode = ssl.CERT_REQUIRED

        return {
            **base_args,
            "ssl": ssl_context,
        }

    # Local development (no SSL)
    return base_args

    connect_args: dict = {
        # Disable asyncpg prepared statement cache.
        # Prevents InvalidCachedStatementError after schema changes or
        # when connections are reused across migrations.
        "prepared_statement_cache_size": 0,
    }

    if settings.environment == "production":
        ctx = ssl.create_default_context()
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.check_hostname = True
        connect_args["ssl"] = ctx
        logger.debug("PostgreSQL SSL: CERT_REQUIRED enabled (production)")
    else:
        # Local dev PostgreSQL typically has no SSL configured
        connect_args["ssl"] = False
        logger.debug("PostgreSQL SSL: disabled (non-production environment)")

    return connect_args


# ── Engine factory ─────────────────────────────────────────────────────────────

def _create_engine():
    settings = get_settings()

    return create_async_engine(
        settings.database_url,
        echo=settings.environment == "development",
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=getattr(settings, "db_pool_size", 10),
        max_overflow=getattr(settings, "db_max_overflow", 20),
        connect_args=_build_connect_args(),
    )

# ── Lazy engine + session factory ──────────────────────────────────────────────
# Engine created on first access, not at import time.
# Prevents side effects during test collection and import.

_engine = None
_AsyncSessionLocal = None


def _get_engine():
    global _engine
    if _engine is None:
        _engine = _create_engine()
    return _engine


def _get_session_factory():
    global _AsyncSessionLocal
    if _AsyncSessionLocal is None:
        _AsyncSessionLocal = async_sessionmaker(
            bind=_get_engine(),
            expire_on_commit=False,
            class_=AsyncSession,
        )
    return _AsyncSessionLocal


# ── Public session factory (used by workers) ───────────────────────────────────

@property  # type: ignore[misc]
def AsyncSessionLocal():  # noqa: N802
    return _get_session_factory()


# Simple callable for workers that can't use the property
def AsyncSessionLocal() -> AsyncSession:  # type: ignore[no-redef]  # noqa: N802
    return _get_session_factory()()


# ── Session manager ────────────────────────────────────────────────────────────

class SessionManager:
    """
    Manages async DB sessions and engine lifecycle.
    Used by main.py lifespan context for startup/shutdown.

    Usage in main.py:
        @asynccontextmanager
        async def lifespan(app: FastAPI):
            yield
            await sessionmanager.close()
    """

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        """
        Context manager providing a DB session with auto commit/rollback.
        For use in background workers and scripts — not in FastAPI routes
        (use get_db() dependency instead).

        Usage:
            async with sessionmanager.session() as db:
                await db.execute(...)
        """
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
        """
        Raw engine connection for DDL operations (e.g. create_all in tests).
        """
        async with _get_engine().begin() as connection:
            yield connection

    async def close(self) -> None:
        """
        Dispose engine connection pool on app shutdown.
        Called by main.py lifespan on shutdown.
        """
        global _engine, _AsyncSessionLocal
        if _engine is not None:
            await _engine.dispose()
            _engine = None
            _AsyncSessionLocal = None
            logger.info("Database engine disposed.")


async def init_db() -> None:
    """
    Create all tables from SQLAlchemy metadata.

    WARNING: For development and testing only.
    In production, use Alembic migrations:
        alembic upgrade head
    """
    async with _get_engine().begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    logger.info("Database tables created via init_db().")


# ── Singleton ──────────────────────────────────────────────────────────────────

sessionmanager = SessionManager()


# ── FastAPI dependency ─────────────────────────────────────────────────────────

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields a DB session per request.

    - Does NOT commit — route handlers are responsible for commit
    - Rolls back on unhandled exception to prevent partial writes
    - Session is closed after the response is sent

    Usage:
        async def my_route(db: AsyncSession = Depends(get_db)):
            ...
            await db.commit()
    """
    factory = _get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise