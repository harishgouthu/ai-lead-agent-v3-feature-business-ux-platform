from __future__ import annotations

"""
Reset database schema by dropping all tables.

Usage:
    python scripts/reset_db.py --yes
"""

import argparse
import asyncio
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.core.config import get_settings
from app.db.models import Base
from app.db.session import _get_engine


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Drop all database tables"
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip confirmation prompt",
    )
    return parser.parse_args()


def confirm_or_exit(auto_yes: bool) -> None:
    if auto_yes:
        return

    answer = input(
        "⚠️  This will DELETE ALL DATA. Type 'reset' to continue: "
    ).strip().lower()

    if answer != "reset":
        print("Cancelled. No changes made.")
        raise SystemExit(1)


async def reset_db() -> None:
    settings = get_settings()

    print(f"Database URL: {settings.database_url}")

    engine = _get_engine()

    # Debug info
    print(f"Engine URL     : {engine.url}")
    print(f"Username       : {engine.url.username}")
    print(f"Database       : {engine.url.database}")
    print(f"Host           : {engine.url.host}")

    async with engine.begin() as conn:
        print("Dropping tables...")
        await conn.run_sync(Base.metadata.drop_all)

    await engine.dispose()

    print("✅ Database reset complete.")


async def main() -> None:
    args = parse_args()
    confirm_or_exit(args.yes)
    await reset_db()


if __name__ == "__main__":
    asyncio.run(main())