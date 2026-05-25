"""make lead fields nullable

Revision ID: 287a4b0a14b8
Revises: 7871186d7156
Create Date: 2026-05-25 16:53:02.463058
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "287a4b0a14b8"
down_revision: Union[str, None] = "7871186d7156"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # Make lead name nullable
    op.alter_column(
        "leads",
        "name",
        existing_type=sa.VARCHAR(length=255),
        nullable=True,
    )

    # Make lead requirement nullable
    op.alter_column(
        "leads",
        "requirement",
        existing_type=sa.TEXT(),
        nullable=True,
    )


def downgrade() -> None:

    # Revert requirement nullable change
    op.alter_column(
        "leads",
        "requirement",
        existing_type=sa.TEXT(),
        nullable=False,
    )

    # Revert name nullable change
    op.alter_column(
        "leads",
        "name",
        existing_type=sa.VARCHAR(length=255),
        nullable=False,
    )