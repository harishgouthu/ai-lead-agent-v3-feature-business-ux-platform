"""add failed_jobs table

Revision ID: 218d365079e1
Revises: 4b610a622171
Create Date: 2026-04-10
"""

from __future__ import annotations

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers
revision: str = '218d365079e1'
down_revision: Union[str, None] = '4b610a622171'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'failed_jobs',
        sa.Column('id', sa.BigInteger(), primary_key=True),
        sa.Column('job_id', sa.String(length=36), nullable=False),
        sa.Column('client_id', sa.String(length=36), nullable=False),
        sa.Column('error', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )

    op.create_index('ix_failed_jobs_job_id', 'failed_jobs', ['job_id'])
    op.create_index('ix_failed_jobs_client_id', 'failed_jobs', ['client_id'])


def downgrade() -> None:
    op.drop_index('ix_failed_jobs_job_id', table_name='failed_jobs')
    op.drop_index('ix_failed_jobs_client_id', table_name='failed_jobs')
    op.drop_table('failed_jobs')