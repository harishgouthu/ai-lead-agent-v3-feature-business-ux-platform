"""add owner fields + lead + lead flow updates

Revision ID: b13219170aeb
Revises: 7871fc6c9baf
Create Date: 2026-05-01 21:06:00.499507
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision: str = 'b13219170aeb'
down_revision = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # =========================================================
    # 🔥 TELEGRAM
    # =========================================================
    op.add_column(
        "telegram_integrations",
        sa.Column("owner_chat_id", sa.String(length=64), nullable=True)
    )

    op.create_index(
        "ix_telegram_owner_chat_id",
        "telegram_integrations",
        ["owner_chat_id"]
    )

    # =========================================================
    # 🔥 WHATSAPP
    # =========================================================
    op.add_column(
        "whatsapp_integrations",
        sa.Column("owner_phone_number", sa.String(length=30), nullable=True)
    )

    op.add_column(
        "whatsapp_integrations",
        sa.Column(
            "notification_numbers",
            sa.JSON(),
            nullable=False,
            server_default="[]"
        )
    )

    op.create_index(
        "ix_whatsapp_owner_phone",
        "whatsapp_integrations",
        ["owner_phone_number"]
    )

    # =========================================================
    # 🔥 LEADS (REAL WORLD FIX)
    # =========================================================

    # ❗ Drop old unique constraint (client_id + session_id)
    op.drop_constraint(
        "uq_leads_client_session",
        "leads",
        type_="unique"
    )

    # 🔥 Add new fields
    op.add_column(
        "leads",
        sa.Column("is_repeat", sa.Boolean(), nullable=False, server_default=sa.false())
    )

    op.add_column(
        "leads",
        sa.Column("last_message", sa.Text(), nullable=True)
    )

    # 🔥 New unique constraint (client_id + phone)
    op.create_unique_constraint(
        "uq_leads_client_phone",
        "leads",
        ["client_id", "phone"]
    )

    # 🔥 Indexes
    op.create_index("ix_leads_phone", "leads", ["phone"])
    op.create_index("ix_leads_status", "leads", ["status"])

    # =========================================================
    # 🔥 LEAD FLOW EVENTS
    # =========================================================

    op.add_column(
        "lead_flow_events",
        sa.Column(
            "event_category",
            sa.String(length=50),
            nullable=False,
            server_default="fsm"
        )
    )

    op.add_column(
        "lead_flow_events",
        sa.Column(
            "is_repeat",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false()
        )
    )

    op.add_column(
        "lead_flow_events",
        sa.Column(
            "message_snapshot",
            sa.Text(),
            nullable=True
        )
    )

    op.create_index(
        "ix_lfe_lead_time",
        "lead_flow_events",
        ["lead_id", "created_at"]
    )


def downgrade() -> None:

    # =========================================================
    # 🔻 LEAD FLOW EVENTS
    # =========================================================
    op.drop_index("ix_lfe_lead_time", table_name="lead_flow_events")
    op.drop_column("lead_flow_events", "message_snapshot")
    op.drop_column("lead_flow_events", "is_repeat")
    op.drop_column("lead_flow_events", "event_category")

    # =========================================================
    # 🔻 LEADS
    # =========================================================
    op.drop_index("ix_leads_status", table_name="leads")
    op.drop_index("ix_leads_phone", table_name="leads")

    op.drop_constraint("uq_leads_client_phone", "leads", type_="unique")

    op.drop_column("leads", "last_message")
    op.drop_column("leads", "is_repeat")

    # 🔻 restore old constraint
    op.create_unique_constraint(
        "uq_leads_client_session",
        "leads",
        ["client_id", "session_id"]
    )

    # =========================================================
    # 🔻 WHATSAPP
    # =========================================================
    op.drop_index("ix_whatsapp_owner_phone", table_name="whatsapp_integrations")
    op.drop_column("whatsapp_integrations", "notification_numbers")
    op.drop_column("whatsapp_integrations", "owner_phone_number")

    # =========================================================
    # 🔻 TELEGRAM
    # =========================================================
    op.drop_index("ix_telegram_owner_chat_id", table_name="telegram_integrations")
    op.drop_column("telegram_integrations", "owner_chat_id")