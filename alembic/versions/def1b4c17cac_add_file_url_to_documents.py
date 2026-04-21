"""add file_url to documents

Revision ID: def1b4c17cac
Revises: b0abaa9d5222
Create Date: 2026-04-21 12:34:49.671345

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'def1b4c17cac'
down_revision: Union[str, None] = 'b0abaa9d5222'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'documents',
        sa.Column('file_url', sa.Text(), nullable=True)
    )

    op.create_index(
        'ix_documents_file_url',
        'documents',
        ['file_url'],
        unique=False
    )

def downgrade() -> None:
    op.drop_index('ix_documents_file_url', table_name='documents')
    op.drop_column('documents', 'file_url')