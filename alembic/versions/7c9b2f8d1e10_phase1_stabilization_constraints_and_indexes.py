"""phase1 stabilization constraints and indexes

Revision ID: 7c9b2f8d1e10
Revises: 136e31fbd0c3
Create Date: 2026-04-04 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '7c9b2f8d1e10'
down_revision: Union[str, None] = '136e31fbd0c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint(
        'uq_chat_sessions_client_channel_external',
        'chat_sessions',
        ['client_id', 'channel', 'external_id'],
    )
    op.create_unique_constraint(
        'uq_leads_client_session',
        'leads',
        ['client_id', 'session_id'],
    )

    dialect = op.get_bind().dialect.name
    if dialect == 'postgresql':
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_clients_whatsapp_phone_number_id "
            "ON clients ((notification_config->>'whatsapp_phone_number_id'))"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_clients_whatsapp_display_phone_number "
            "ON clients ((notification_config->>'display_phone_number'))"
        )
    elif dialect == 'sqlite':
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_clients_whatsapp_phone_number_id "
            "ON clients (json_extract(notification_config, '$.whatsapp_phone_number_id'))"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_clients_whatsapp_display_phone_number "
            "ON clients (json_extract(notification_config, '$.display_phone_number'))"
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect in {'postgresql', 'sqlite'}:
        op.execute("DROP INDEX IF EXISTS ix_clients_whatsapp_display_phone_number")
        op.execute("DROP INDEX IF EXISTS ix_clients_whatsapp_phone_number_id")

    op.drop_constraint('uq_leads_client_session', 'leads', type_='unique')
    op.drop_constraint('uq_chat_sessions_client_channel_external', 'chat_sessions', type_='unique')
