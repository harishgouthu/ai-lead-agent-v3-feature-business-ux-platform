"""update chat flow template unique constraints

Revision ID: c16cb10f2f18
Revises: b70f347db449
Create Date: 2026-06-05 10:45:23.043667
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.

revision: str = "c16cb10f2f18"
down_revision: Union[str, None] = "b70f347db449"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # Remove old constraint:
    # One system template per business category
    # ------------------------------------------------------------------
    op.drop_index(
        "uq_system_template_per_category",
        table_name="chat_flow_templates",
    )

    # ------------------------------------------------------------------
    # System templates
    #
    # Allows:
    # real_estate/property_search_flow
    # real_estate/site_visit_flow
    # real_estate/rental_flow
    #
    # Blocks duplicate system flow names within same category
    # ------------------------------------------------------------------
    op.create_index(
        "uq_system_flow_template",
        "chat_flow_templates",
        ["business_category", "flow_name"],
        unique=True,
        postgresql_where=sa.text(
            "client_id IS NULL"
        ),
    )

    # ------------------------------------------------------------------
    # Tenant templates
    #
    # Allows:
    # client_a/property_search_flow
    # client_b/property_search_flow
    #
    # Blocks:
    # client_a/property_search_flow
    # client_a/property_search_flow
    # ------------------------------------------------------------------
    op.create_index(
        "uq_tenant_flow_template",
        "chat_flow_templates",
        ["client_id", "flow_name"],
        unique=True,
        postgresql_where=sa.text(
            "client_id IS NOT NULL"
        ),
    )


def downgrade() -> None:
    # ------------------------------------------------------------------
    # Remove new indexes
    # ------------------------------------------------------------------
    op.drop_index(
        "uq_tenant_flow_template",
        table_name="chat_flow_templates",
    )

    op.drop_index(
        "uq_system_flow_template",
        table_name="chat_flow_templates",
    )

    # ------------------------------------------------------------------
    # Restore original constraint
    # ------------------------------------------------------------------
    op.create_index(
        "uq_system_template_per_category",
        "chat_flow_templates",
        ["business_category", "is_system_template"],
        unique=True,
        postgresql_where=sa.text(
            "is_system_template = TRUE AND client_id IS NULL"
        ),
    )