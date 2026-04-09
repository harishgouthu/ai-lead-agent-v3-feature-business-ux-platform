"""add new content types

Revision ID: b4420af707e1
Revises: 7c9b2f8d1e10
Create Date: 2026-04-09 19:08:46.800616

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b4420af707e1'
down_revision: Union[str, None] = '7c9b2f8d1e10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.execute("ALTER TYPE contenttypeenum ADD VALUE IF NOT EXISTS 'about'")
    op.execute("ALTER TYPE contenttypeenum ADD VALUE IF NOT EXISTS 'onboarding'")
    op.execute("ALTER TYPE contenttypeenum ADD VALUE IF NOT EXISTS 'troubleshooting'")
    op.execute("ALTER TYPE contenttypeenum ADD VALUE IF NOT EXISTS 'use_cases'")


def downgrade():
    # PostgreSQL does not support removing enum values easily
    pass


def downgrade() -> None:
    pass
