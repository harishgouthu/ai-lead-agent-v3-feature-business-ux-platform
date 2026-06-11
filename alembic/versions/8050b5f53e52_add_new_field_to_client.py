"""add new field to client

Revision ID: 8050b5f53e52
Revises: bd578f348a14
Create Date: 2026-06-11 15:37:10.514329
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "8050b5f53e52"
down_revision: Union[str, None] = "bd578f348a14"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create missing index
    op.create_index(
        op.f("ix_business_templates_deleted_at"),
        "business_templates",
        ["deleted_at"],
        unique=False,
    )

    # Add column with default value for existing rows
    op.add_column(
        "clients",
        sa.Column(
            "llm_settings",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json")
        ),
    )

    # Optional: remove DB default after backfilling
    op.alter_column(
        "clients",
        "llm_settings",
        server_default=None,
    )


def downgrade() -> None:
    op.drop_column("clients", "llm_settings")

    op.drop_index(
        op.f("ix_business_templates_deleted_at"),
        table_name="business_templates",
    )