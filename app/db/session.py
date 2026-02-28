from __future__ import annotations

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

settings = get_settings()


# ── SSL context ───────────────────────────────────────────────────────────────
def _build_connect_args() -> dict:
    """
    Build connect_args based on database type.

    PostgreSQL:
        - SSL verification
        - Disable asyncpg statement cache (prevents schema cache errors)

    SQLite:
        - No extra args
    """
    if "postgresql" in settings.database_url:
        ctx = ssl.create_default_context()
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.check_hostname = True

        return {
            "ssl": ctx,
            # Disable asyncpg's prepared statement cache.
            # This avoids `InvalidCachedStatementError` after schema changes.
            "prepared_statement_cache_size": 0,
        }

    return {}

# ── engine ────────────────────────────────────────────────────────────────────
engine = create_async_engine(
    settings.database_url,
    echo=settings.environment == "development",  # SQL logs in dev only
    future=True,
    pool_pre_ping=True,      # verify connection before using from pool
    pool_recycle=300,        # recycle connections every 5 minutes
    connect_args=_build_connect_args(),
)

# ── session factory ───────────────────────────────────────────────────────────
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    class_=AsyncSession,
)


# ── session manager ───────────────────────────────────────────────────────────
class SessionManager:
    """
    Manages async DB sessions and engine lifecycle.
    Used by main.py lifespan for startup/shutdown.
    """

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        """
        Context manager for DB sessions with auto commit/rollback.
        Usage:
            async with sessionmanager.session() as session:
                ...
        """
        async with AsyncSessionLocal() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    @asynccontextmanager
    async def connect(self) -> AsyncGenerator[AsyncConnection, None]:
        """
        Context manager for raw DB connections.
        Used for DDL operations like create_all.
        """
        async with engine.begin() as connection:
            yield connection

    async def close(self) -> None:
        """
        Dispose engine on shutdown.
        Called by main.py lifespan on app shutdown.
        """
        await engine.dispose()


async def init_db() -> None:
    """Create all database tables if they do not exist."""
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)



# ── singleton instance used by main.py ───────────────────────────────────────
sessionmanager = SessionManager()


# ── FastAPI dependency ────────────────────────────────────────────────────────
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency for route handlers.
    Usage:
        async def my_route(db: AsyncSession = Depends(get_db)):
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
