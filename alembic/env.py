from __future__ import annotations
from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.append(str(BASE_DIR))

from app.core.config import get_settings
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from app.db.models import Base

# ── alembic config ────────────────────────────────────────────────────────────
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


# ── convert async DB URL to sync URL for alembic ─────────────────────────────
def get_sync_url() -> str:
    """
    Alembic requires a sync driver.
    Convert async drivers from .env to their sync equivalents.

    postgresql+asyncpg  →  postgresql+psycopg2
    sqlite+aiosqlite    →  sqlite
    ssl param also converted for psycopg2 compatibility
    """
    url: str = get_settings().database_url

    # PostgreSQL: asyncpg → psycopg2
    url = url.replace("postgresql+asyncpg", "postgresql+psycopg2")

    # SQLite: aiosqlite → plain sqlite
    url = url.replace("sqlite+aiosqlite", "sqlite")

    # SSL param: asyncpg style → psycopg2 style
    url = url.replace("?ssl=require", "?sslmode=require")

    return url


# inject sync URL — single source of truth from .env via get_settings()
config.set_main_option("sqlalchemy.url", get_sync_url())


# ── migrations ────────────────────────────────────────────────────────────────
def run_migrations_offline() -> None:
    """Run migrations without a live DB connection (generates SQL only)."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations with a live DB connection."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,        # detect column type changes
            compare_server_default=True,  # detect default value changes
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()