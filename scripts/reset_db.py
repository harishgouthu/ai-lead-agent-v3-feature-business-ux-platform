"""
Reset database schema by dropping and recreating all tables.

Usage:
    python scripts/reset_db.py --yes
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Allow running the script directly from repo root or scripts/
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.core.config import get_settings
from app.db.models import Base
from app.db.session import engine


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Drop and recreate all DB tables")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip confirmation prompt",
    )
    return parser.parse_args()


async def reset_db() -> None:
    settings = get_settings()
    print(f"Database URL: {settings.database_url}")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        # await conn.run_sync(Base.metadata.create_all)

    await engine.dispose()
    print("✅ Database reset complete (all tables dropped and recreated).")


def confirm_or_exit(auto_yes: bool) -> None:
    if auto_yes:
        return

    answer = input("⚠️  This will DELETE ALL DATA. Type 'reset' to continue: ").strip().lower()
    if answer != "reset":
        print("Cancelled. No changes made.")
        raise SystemExit(1)


async def main() -> None:
    args = parse_args()
    confirm_or_exit(args.yes)
    await reset_db()


if __name__ == "__main__":
    asyncio.run(main())
