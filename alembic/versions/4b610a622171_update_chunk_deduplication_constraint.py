"""update chunk deduplication constraint

Revision ID: 4b610a622171
Revises: b4420af707e1
Create Date: 2026-04-10 11:53:21.248787

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4b610a622171'
down_revision: Union[str, None] = 'b4420af707e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 🔥 Drop old wrong constraint
    op.drop_constraint(
        "uq_chunk_doc_index",
        "document_chunks",
        type_="unique"
    )

    # 🔥 Create new correct partial unique index
    op.create_index(
        "uq_doc_chunk_hash_active",
        "document_chunks",
        ["document_id", "chunk_hash"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    # Remove new index
    op.drop_index(
        "uq_doc_chunk_hash_active",
        table_name="document_chunks"
    )

    # Restore old constraint
    op.create_unique_constraint(
        "uq_chunk_doc_index",
        "document_chunks",
        ["document_id", "chunk_index"]
    )
