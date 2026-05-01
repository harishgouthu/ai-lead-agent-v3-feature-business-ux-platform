"""add telegram integration and improve whatsapp constraints

Revision ID: 7871fc6c9baf
Revises: 830b9e2be445
Create Date: 2026-05-01

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7871fc6c9baf'
down_revision: Union[str, None] = '830b9e2be445'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # ✅ Create TelegramIntegration table
    op.create_table(
        'telegram_integrations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('client_id', sa.String(length=36), nullable=False),
        sa.Column('encrypted_bot_token', sa.Text(), nullable=False),
        sa.Column('bot_username', sa.String(length=255), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('client_id', 'bot_username', name='uq_client_telegram_bot'),
    )

    # ✅ Indexes for fast lookup
    op.create_index(
        'ix_telegram_bot_token',
        'telegram_integrations',
        ['encrypted_bot_token'],
        unique=False
    )

    op.create_index(
        'ix_telegram_integrations_client_id',
        'telegram_integrations',
        ['client_id'],
        unique=False
    )

    # ✅ WhatsApp performance improvement
    op.create_index(
        'ix_whatsapp_phone_number_id',
        'whatsapp_integrations',
        ['phone_number_id'],
        unique=False
    )

    # ⚠️ Optional constraint (ONLY if data is clean)
    op.create_unique_constraint(
        'uq_client_waba',
        'whatsapp_integrations',
        ['client_id', 'whatsapp_business_account_id']
    )


def downgrade() -> None:

    # ⚠️ Remove WhatsApp constraint
    op.drop_constraint(
        'uq_client_waba',
        'whatsapp_integrations',
        type_='unique'
    )

    op.drop_index(
        'ix_whatsapp_phone_number_id',
        table_name='whatsapp_integrations'
    )

    # ✅ Drop Telegram indexes
    op.drop_index(
        'ix_telegram_integrations_client_id',
        table_name='telegram_integrations'
    )

    op.drop_index(
        'ix_telegram_bot_token',
        table_name='telegram_integrations'
    )

    # ✅ Drop table
    op.drop_table('telegram_integrations')