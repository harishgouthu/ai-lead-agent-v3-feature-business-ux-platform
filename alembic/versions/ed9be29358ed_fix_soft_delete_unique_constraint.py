"""fix soft delete unique constraint

Revision ID: ed9be29358ed
Revises: ce57404f5ae9
Create Date: 2026-04-15 18:40:51.175932
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ed9be29358ed'
down_revision: Union[str, None] = 'ce57404f5ae9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 🔴 Drop old unique constraint (if exists)
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM information_schema.table_constraints
                WHERE constraint_name = 'uq_client_file_hash'
                  AND table_name = 'documents'
            ) THEN
                ALTER TABLE documents
                DROP CONSTRAINT uq_client_file_hash;
            END IF;
        END$$;
    """)

    # 🔴 Drop index if accidentally created earlier
    op.execute("""
        DROP INDEX IF EXISTS uq_client_file_hash;
    """)

    # ✅ Create partial unique index (soft delete aware)
    op.create_index(
        "uq_client_file_hash_active",
        "documents",
        ["client_id", "file_hash"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL")
    )


def downgrade() -> None:
    # 🔴 Drop partial unique index
    op.drop_index("uq_client_file_hash_active", table_name="documents")

    # ✅ Restore old unique constraint
    op.create_unique_constraint(
        "uq_client_file_hash",
        "documents",
        ["client_id", "file_hash"]
    )