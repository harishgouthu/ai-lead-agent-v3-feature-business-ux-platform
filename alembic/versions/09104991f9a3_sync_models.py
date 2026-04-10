"""sync models (FINAL SAFE)

Revision ID: 09104991f9a3
Revises: 3dac270cb86e
Create Date: 2026-04-10
"""

from __future__ import annotations
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '09104991f9a3'
down_revision: Union[str, None] = '3dac270cb86e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # ── ChatMessage indexes ─────────────────────────
    op.create_index(
        "ix_chat_messages_created_at",
        "chat_messages",
        ["created_at"],
        unique=False
    )

    op.create_index(
        "ix_chat_messages_role",
        "chat_messages",
        ["role"],
        unique=False
    )

    op.create_index(
        "ix_chat_messages_session_role",
        "chat_messages",
        ["session_id", "role"],
        unique=False
    )

    # ── DocumentChunk (ONLY required field) ─────────
    op.add_column(
        "document_chunks",
        sa.Column(
            "retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0"
        )
    )

    op.create_index(
        "ix_document_chunks_retry_count",
        "document_chunks",
        ["retry_count"],
        unique=False
    )

    # ── Document ───────────────────────────────────
    op.add_column(
        "documents",
        sa.Column(
            "version",
            sa.Integer(),
            nullable=False,
            server_default="1"
        )
    )

    op.create_index(
        "ix_documents_version",
        "documents",
        ["version"],
        unique=False
    )

    # ── FailedJob ──────────────────────────────────
    op.add_column(
        "failed_jobs",
        sa.Column(
            "retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0"
        )
    )

    op.add_column(
        "failed_jobs",
        sa.Column(
            "next_retry_at",
            sa.DateTime(timezone=True),
            nullable=True
        )
    )

    op.create_index(
        "ix_failed_jobs_retry",
        "failed_jobs",
        ["next_retry_at"],
        unique=False
    )

    op.create_foreign_key(
        "fk_failed_jobs_job_id",
        "failed_jobs",
        "ingestion_jobs",
        ["job_id"],
        ["id"],
        ondelete="CASCADE"
    )

    # ── IngestionJob ───────────────────────────────
    op.add_column(
        "ingestion_jobs",
        sa.Column(
            "next_retry_at",
            sa.DateTime(timezone=True),
            nullable=True
        )
    )

    op.add_column(
        "ingestion_jobs",
        sa.Column(
            "priority",
            sa.Integer(),
            nullable=False,
            server_default="5"
        )
    )

    op.create_index(
        "ix_ingestion_retry",
        "ingestion_jobs",
        ["status", "next_retry_at"],
        unique=False
    )

    op.create_index(
        "ix_ingestion_priority",
        "ingestion_jobs",
        ["priority", "queued_at"],
        unique=False
    )

    op.create_index(
        "ix_ingestion_status_client",
        "ingestion_jobs",
        ["status", "client_id"],
        unique=False
    )


def downgrade() -> None:

    # ── IngestionJob ───────────────────────────────
    op.drop_index("ix_ingestion_status_client", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_priority", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_retry", table_name="ingestion_jobs")
    op.drop_column("ingestion_jobs", "priority")
    op.drop_column("ingestion_jobs", "next_retry_at")

    # ── FailedJob ──────────────────────────────────
    op.drop_constraint("fk_failed_jobs_job_id", "failed_jobs", type_="foreignkey")
    op.drop_index("ix_failed_jobs_retry", table_name="failed_jobs")
    op.drop_column("failed_jobs", "next_retry_at")
    op.drop_column("failed_jobs", "retry_count")

    # ── Document ───────────────────────────────────
    op.drop_index("ix_documents_version", table_name="documents")
    op.drop_column("documents", "version")

    # ── DocumentChunk ──────────────────────────────
    op.drop_index("ix_document_chunks_retry_count", table_name="document_chunks")
    op.drop_column("document_chunks", "retry_count")

    # ── ChatMessage ────────────────────────────────
    op.drop_index("ix_chat_messages_session_role", table_name="chat_messages")
    op.drop_index("ix_chat_messages_role", table_name="chat_messages")
    op.drop_index("ix_chat_messages_created_at", table_name="chat_messages")