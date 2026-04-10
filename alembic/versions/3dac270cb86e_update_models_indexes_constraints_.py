"""update models (indexes, constraints, optimizations)

Revision ID: 3dac270cb86e
Revises: 218d365079e1
Create Date: 2026-04-10 16:34:27.583906

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3dac270cb86e'
down_revision: Union[str, None] = '218d365079e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:

    op.create_index(
        'ix_chat_messages_session_time',
        'chat_messages',
        ['session_id', 'created_at'],
        unique=False
    )

    op.create_index(
        'ix_chunks_retrieval',
        'document_chunks',
        ['client_id', 'embedding_id'],
        unique=False,
        postgresql_where=sa.text('deleted_at IS NULL')
    )

    op.create_index(
        'ix_chunks_type_active',
        'document_chunks',
        ['client_id', 'content_type', 'deleted_at'],
        unique=False
    )

    op.create_index(
        'ix_failed_jobs_client_time',
        'failed_jobs',
        ['client_id', 'created_at'],
        unique=False
    )

    op.create_foreign_key(
        "fk_failed_jobs_client_id",
        "failed_jobs",
        "clients",
        ["client_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:

    op.drop_constraint(
        "fk_failed_jobs_client_id",
        'failed_jobs',
        type_='foreignkey'
    )

    op.drop_index('ix_failed_jobs_client_time', table_name='failed_jobs')
    op.drop_index('ix_chunks_type_active', table_name='document_chunks')
    op.drop_index(
        'ix_chunks_retrieval',
        table_name='document_chunks',
        postgresql_where=sa.text('deleted_at IS NULL')
    )
    op.drop_index('ix_chat_messages_session_time', table_name='chat_messages')