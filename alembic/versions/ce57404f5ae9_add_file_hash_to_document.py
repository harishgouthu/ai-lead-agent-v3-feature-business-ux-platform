"""add file_hash to document

Revision ID: ce57404f5ae9
Revises: eca3b5090f89
Create Date: 2026-04-11

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision: str = 'ce57404f5ae9'
down_revision: Union[str, None] = 'eca3b5090f89'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # ─────────────────────────────────────────────
    # 🔴 DOCUMENT_CHUNKS FIX (CRITICAL)
    # ─────────────────────────────────────────────

    # Add embedding_status safely
    op.add_column(
        'document_chunks',
        sa.Column('embedding_status', sa.String(length=16), nullable=True)
    )

    op.execute(
        "UPDATE document_chunks SET embedding_status = 'pending' WHERE embedding_status IS NULL"
    )

    op.alter_column(
        'document_chunks',
        'embedding_status',
        nullable=False
    )

    # Other columns (safe nullable)
    op.add_column('document_chunks', sa.Column('vector_namespace', sa.String(length=128), nullable=True))
    op.add_column('document_chunks', sa.Column('embedding_created_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('document_chunks', sa.Column('processing_error', sa.Text(), nullable=True))

    op.create_index('ix_chunks_embedding_status', 'document_chunks', ['client_id', 'embedding_status'], unique=False)
    op.create_index('ix_document_chunks_embedding_status', 'document_chunks', ['embedding_status'], unique=False)
    op.create_index('ix_document_chunks_index_version', 'document_chunks', ['index_version'], unique=False)

    # ─────────────────────────────────────────────
    # 🔴 DOCUMENT FIX (CRITICAL)
    # ─────────────────────────────────────────────

    op.add_column(
        'documents',
        sa.Column('file_hash', sa.String(length=64), nullable=True)
    )

    # Backfill with deterministic fallback
    op.execute(
        "UPDATE documents SET file_hash = 'legacy_' || id::text WHERE file_hash IS NULL"
    )

    op.alter_column(
        'documents',
        'file_hash',
        nullable=False
    )

    op.create_index('ix_documents_client_hash', 'documents', ['client_id', 'file_hash'], unique=False)
    op.create_index('ix_documents_file_hash', 'documents', ['file_hash'], unique=False)

    op.create_unique_constraint(
        'uq_client_file_hash',
        'documents',
        ['client_id', 'file_hash']
    )

    # ─────────────────────────────────────────────
    # 🔧 CLEAN SAFE ALTERS
    # ─────────────────────────────────────────────

    op.alter_column(
        'documents',
        'version',
        existing_type=sa.INTEGER(),
        server_default=None,
        existing_nullable=False
    )

    op.alter_column(
        'document_chunks',
        'retry_count',
        existing_type=sa.INTEGER(),
        server_default=None,
        existing_nullable=False
    )

    op.alter_column(
        'failed_jobs',
        'retry_count',
        existing_type=sa.INTEGER(),
        server_default=None,
        existing_nullable=False
    )

    op.alter_column(
        'ingestion_jobs',
        'priority',
        existing_type=sa.INTEGER(),
        server_default=None,
        existing_nullable=False
    )


def downgrade() -> None:

    op.drop_constraint('uq_client_file_hash', 'documents', type_='unique')
    op.drop_index('ix_documents_file_hash', table_name='documents')
    op.drop_index('ix_documents_client_hash', table_name='documents')
    op.drop_column('documents', 'file_hash')

    op.drop_index('ix_document_chunks_index_version', table_name='document_chunks')
    op.drop_index('ix_document_chunks_embedding_status', table_name='document_chunks')
    op.drop_index('ix_chunks_embedding_status', table_name='document_chunks')

    op.drop_column('document_chunks', 'processing_error')
    op.drop_column('document_chunks', 'embedding_created_at')
    op.drop_column('document_chunks', 'vector_namespace')
    op.drop_column('document_chunks', 'embedding_status')