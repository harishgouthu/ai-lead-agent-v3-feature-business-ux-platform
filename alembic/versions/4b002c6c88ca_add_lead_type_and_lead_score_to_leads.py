"""add lead_type and lead_score to leads

Revision ID: 4b002c6c88ca
Revises: 1ba72f013a47
Create Date: 2026-05-04 14:47:25.675710

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '4b002c6c88ca'
down_revision: Union[str, None] = '1ba72f013a47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    # 🔥 ADD COLUMNS
    op.add_column('leads', sa.Column('lead_type', sa.String(length=20), nullable=True))
    op.add_column('leads', sa.Column('lead_score', sa.Integer(), nullable=True))

    # 🔥 ADD INDEXES
    op.create_index('ix_leads_lead_type', 'leads', ['lead_type'], unique=False)
    op.create_index('ix_leads_lead_score', 'leads', ['lead_score'], unique=False)


def downgrade() -> None:
    # 🔥 REMOVE INDEXES
    op.drop_index('ix_leads_lead_score', table_name='leads')
    op.drop_index('ix_leads_lead_type', table_name='leads')

    # 🔥 REMOVE COLUMNS
    op.drop_column('leads', 'lead_score')
    op.drop_column('leads', 'lead_type')