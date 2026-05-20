"""add paused state to leadfsmstate enum

Revision ID: 43076b31fe57
Revises: 4b002c6c88ca
Create Date: 2026-05-20 13:07:28.890055

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '43076b31fe57'
down_revision: Union[str, None] = '4b002c6c88ca'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE leadfsmstate ADD VALUE 'PAUSED';"
    )


def downgrade() -> None:
    pass