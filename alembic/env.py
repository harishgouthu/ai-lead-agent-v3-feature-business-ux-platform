from __future__ import annotations

import sys
from pathlib import Path

# ✅ Add project root to PYTHONPATH
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

# ✅ Load environment variables
from dotenv import load_dotenv
load_dotenv(BASE_DIR / ".env")

from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import get_settings
from app.db.models import Base
import app.db.models  # IMPORTANT: register models

# ── alembic config ─────────────────────────────────────────
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


# ── convert async DB URL to sync URL ───────────────────────
def get_sync_url() -> str:
    url: str = get_settings().database_url

    url = url.replace("postgresql+asyncpg", "postgresql+psycopg2")
    url = url.replace("sqlite+aiosqlite", "sqlite")
    url = url.replace("?ssl=require", "?sslmode=require")

    return url


config.set_main_option("sqlalchemy.url", get_sync_url())


# ── migrations ─────────────────────────────────────────────
def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()