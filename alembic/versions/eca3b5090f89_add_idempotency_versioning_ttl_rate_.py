"""add idempotency, versioning, ttl, rate limiting"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'eca3b5090f89'
down_revision: Union[str, None] = '09104991f9a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ✅ Rate limit table
    op.create_table(
        'rate_limit_logs',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('client_id', sa.String(length=36), nullable=False),
        sa.Column('ip_address', sa.String(length=64), nullable=False),
        sa.Column('request_count', sa.Integer(), nullable=False),
        sa.Column('window_start', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )

    op.create_index('ix_rate_limit_logs_client_id', 'rate_limit_logs', ['client_id'])
    op.create_index('ix_rate_limit_logs_ip_address', 'rate_limit_logs', ['ip_address'])
    op.create_index('ix_rate_limit_logs_window_start', 'rate_limit_logs', ['window_start'])
    op.create_index('ix_rate_limit_lookup', 'rate_limit_logs', ['client_id', 'ip_address', 'window_start'])

    op.create_index(
        'uq_rate_limit_window',
        'rate_limit_logs',
        ['client_id', 'ip_address', 'window_start'],
        unique=True
    )

    # ✅ ChatMessage
    op.add_column('chat_messages', sa.Column('idempotency_key', sa.String(128), nullable=True))
    op.add_column('chat_messages', sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True))

    op.create_index('ix_chat_messages_expires_at', 'chat_messages', ['expires_at'])
    op.create_index('ix_chat_messages_idempotency_key', 'chat_messages', ['idempotency_key'])

    op.create_index(
        'uq_chat_messages_idempotency',
        'chat_messages',
        ['idempotency_key'],
        unique=True,
        postgresql_where=sa.text('idempotency_key IS NOT NULL')
    )

    # 🔴 FIXED: Add BOTH required columns BEFORE constraint
    op.add_column(
        'document_chunks',
        sa.Column('index_version', sa.Integer(), nullable=False, server_default='1')
    )

    op.add_column(
        'document_chunks',
        sa.Column('document_version', sa.Integer(), nullable=False, server_default='1')
    )

    # remove defaults
    op.alter_column('document_chunks', 'index_version', server_default=None)
    op.alter_column('document_chunks', 'document_version', server_default=None)

    op.create_index('ix_document_chunks_document_version', 'document_chunks', ['document_version'])

    # ✅ NOW SAFE (columns exist)
    op.create_unique_constraint(
        'uq_doc_chunk_position_version',
        'document_chunks',
        ['document_id', 'chunk_index', 'index_version', 'document_version']
    )

    op.create_index(
        'ix_chunks_version',
        'document_chunks',
        ['client_id', 'index_version', 'document_version']
    )

    # ✅ Failed jobs
    op.create_index('ix_failed_jobs_next_retry_at', 'failed_jobs', ['next_retry_at'])

    op.create_index(
        'ix_failed_jobs_unique_active',
        'failed_jobs',
        ['job_id', 'retry_count'],
        unique=True
    )

    # ✅ IngestionJob
    op.add_column('ingestion_jobs', sa.Column('idempotency_key', sa.String(128), nullable=True))

    op.create_index('ix_ingestion_jobs_idempotency_key', 'ingestion_jobs', ['idempotency_key'])
    op.create_index('ix_ingestion_jobs_next_retry_at', 'ingestion_jobs', ['next_retry_at'])
    op.create_index('ix_ingestion_jobs_priority', 'ingestion_jobs', ['priority'])
    op.create_index('ix_ingestion_jobs_status', 'ingestion_jobs', ['status'])
    op.create_index('ix_ingestion_jobs_worker_id', 'ingestion_jobs', ['worker_id'])

    op.create_index(
        'uq_active_ingestion_job',
        'ingestion_jobs',
        ['document_id'],
        unique=True,
        postgresql_where=sa.text("status IN ('queued','chunking','embedding','indexing')")
    )

    op.create_index(
        'uq_ingestion_idempotency',
        'ingestion_jobs',
        ['idempotency_key'],
        unique=True,
        postgresql_where=sa.text('idempotency_key IS NOT NULL')
    )

    # ✅ TTL
    op.add_column('intent_decision_logs', sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_intent_decision_logs_expires_at', 'intent_decision_logs', ['expires_at'])

    op.add_column('retrieval_traces', sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_retrieval_traces_expires_at', 'retrieval_traces', ['expires_at'])


def downgrade() -> None:
    op.drop_index('ix_retrieval_traces_expires_at', table_name='retrieval_traces')
    op.drop_column('retrieval_traces', 'expires_at')

    op.drop_index('ix_intent_decision_logs_expires_at', table_name='intent_decision_logs')
    op.drop_column('intent_decision_logs', 'expires_at')

    op.drop_index('uq_ingestion_idempotency', table_name='ingestion_jobs')
    op.drop_index('uq_active_ingestion_job', table_name='ingestion_jobs')

    op.drop_index('ix_ingestion_jobs_worker_id', table_name='ingestion_jobs')
    op.drop_index('ix_ingestion_jobs_status', table_name='ingestion_jobs')
    op.drop_index('ix_ingestion_jobs_priority', table_name='ingestion_jobs')
    op.drop_index('ix_ingestion_jobs_next_retry_at', table_name='ingestion_jobs')
    op.drop_index('ix_ingestion_jobs_idempotency_key', table_name='ingestion_jobs')

    op.drop_column('ingestion_jobs', 'idempotency_key')

    op.drop_index('ix_failed_jobs_unique_active', table_name='failed_jobs')
    op.drop_index('ix_failed_jobs_next_retry_at', table_name='failed_jobs')

    op.drop_constraint('uq_doc_chunk_position_version', 'document_chunks', type_='unique')
    op.drop_index('ix_chunks_version', table_name='document_chunks')
    op.drop_index('ix_document_chunks_document_version', table_name='document_chunks')

    # 🔴 Drop BOTH columns
    op.drop_column('document_chunks', 'document_version')
    op.drop_column('document_chunks', 'index_version')

    op.drop_index('uq_chat_messages_idempotency', table_name='chat_messages')
    op.drop_index('ix_chat_messages_idempotency_key', table_name='chat_messages')
    op.drop_index('ix_chat_messages_expires_at', table_name='chat_messages')
    op.drop_column('chat_messages', 'expires_at')
    op.drop_column('chat_messages', 'idempotency_key')

    op.drop_index('uq_rate_limit_window', table_name='rate_limit_logs')
    op.drop_index('ix_rate_limit_lookup', table_name='rate_limit_logs')
    op.drop_index('ix_rate_limit_logs_window_start', table_name='rate_limit_logs')
    op.drop_index('ix_rate_limit_logs_ip_address', table_name='rate_limit_logs')
    op.drop_index('ix_rate_limit_logs_client_id', table_name='rate_limit_logs')

    op.drop_table('rate_limit_logs')