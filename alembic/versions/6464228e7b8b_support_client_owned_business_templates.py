
"""support client owned business templates

Revision ID: 6464228e7b8b
Revises: 30185908448b
Create Date: 2026-06-28

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "6464228e7b8b"
down_revision: Union[str, None] = "30185908448b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # Business Templates
    # ------------------------------------------------------------------

    op.add_column(
        "business_templates",
        sa.Column("client_id", sa.String(length=36), nullable=True),
    )

    op.add_column(
        "business_templates",
        sa.Column(
            "is_system_template",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )

    op.add_column(
        "business_templates",
        sa.Column(
            "is_default",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    op.add_column(
        "business_templates",
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )

    op.create_index(
        op.f("ix_business_templates_client_id"),
        "business_templates",
        ["client_id"],
        unique=False,
    )

    op.create_index(
        op.f("ix_business_templates_is_system_template"),
        "business_templates",
        ["is_system_template"],
        unique=False,
    )

    op.create_foreign_key(
        "fk_business_templates_client_id",
        "business_templates",
        "clients",
        ["client_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # ------------------------------------------------------------------
    # Chat Flow Templates
    # ------------------------------------------------------------------

    op.add_column(
        "chat_flow_templates",
        sa.Column(
            "business_template_id",
            sa.Integer(),
            nullable=True,
        ),
    )

    op.create_index(
        op.f("ix_chat_flow_templates_business_template_id"),
        "chat_flow_templates",
        ["business_template_id"],
        unique=False,
    )

    op.create_foreign_key(
        "fk_chat_flow_templates_business_template_id",
        "chat_flow_templates",
        "business_templates",
        ["business_template_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # ------------------------------------------------------------------
    # NOTE
    # ------------------------------------------------------------------
    #
    # business_template_id is intentionally nullable during this
    # migration.
    #
    # Existing flows can later be linked to their corresponding
    # BusinessTemplate.
    #
    # After all data has been migrated and verified,
    # create a second migration to make:
    #
    # business_template_id NOT NULL
    #
    # ------------------------------------------------------------------


def downgrade() -> None:

    op.drop_constraint(
        "fk_chat_flow_templates_business_template_id",
        "chat_flow_templates",
        type_="foreignkey",
    )

    op.drop_index(
        op.f("ix_chat_flow_templates_business_template_id"),
        table_name="chat_flow_templates",
    )

    op.drop_column(
        "chat_flow_templates",
        "business_template_id",
    )

    op.drop_constraint(
        "fk_business_templates_client_id",
        "business_templates",
        type_="foreignkey",
    )

    op.drop_index(
        op.f("ix_business_templates_is_system_template"),
        table_name="business_templates",
    )

    op.drop_index(
        op.f("ix_business_templates_client_id"),
        table_name="business_templates",
    )

    op.drop_column(
        "business_templates",
        "display_order",
    )

    op.drop_column(
        "business_templates",
        "is_default",
    )

    op.drop_column(
        "business_templates",
        "is_system_template",
    )

    op.drop_column(
        "business_templates",
        "client_id",
    )

