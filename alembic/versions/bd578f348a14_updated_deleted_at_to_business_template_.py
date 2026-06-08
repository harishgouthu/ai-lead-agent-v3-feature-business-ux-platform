"""updated deleted_at to business template model

Revision ID: bd578f348a14
Revises: e72c1ea215a6
Create Date: 2026-06-07 15:56:42.035731
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "bd578f348a14"
down_revision: Union[str, None] = "e72c1ea215a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add deleted_at column
    op.add_column(
        "business_templates",
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    # Add composite index
    op.create_index(
        "ix_business_template_active_deleted",
        "business_templates",
        ["is_active", "deleted_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_business_template_active_deleted",
        table_name="business_templates",
    )

    op.drop_column(
        "business_templates",
        "deleted_at",
    )