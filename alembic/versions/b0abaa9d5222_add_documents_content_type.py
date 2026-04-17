"""add documents content type

Revision ID: b0abaa9d5222
Revises: ed9be29358ed
Create Date: 2026-04-17 22:18:16.622848

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b0abaa9d5222'
down_revision: Union[str, None] = 'ed9be29358ed'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 🔥 Add new enum value safely (PostgreSQL)
    op.execute(
        "ALTER TYPE contenttypeenum ADD VALUE IF NOT EXISTS 'documents';"
    )


def downgrade() -> None:
    # ⚠️ PostgreSQL does NOT support removing enum values easily
    # So we leave this empty intentionally
    pass