"""add lowercase paused enum

Revision ID: 7871186d7156
Revises: 43076b31fe57
Create Date: 2026-05-21 13:19:04.118542

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7871186d7156'
down_revision: Union[str, None] = '43076b31fe57'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():

    op.execute(
        "ALTER TYPE leadfsmstate "
        "ADD VALUE IF NOT EXISTS 'paused';"
    )


def downgrade():
    pass
