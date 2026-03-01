"""production_schema

Revision ID: 001_production_schema
Revises:
Create Date: 2026-03-02 00:00:00.000000
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "001_production_schema"
down_revision: str | None = None
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


role_enum = sa.Enum("admin", "owner", "viewer", name="roleenum")
lead_capture_mode_enum = sa.Enum("always", "intent", "disabled", name="leadcapturemode")
document_status_enum = sa.Enum("pending", "processing", "ready", "failed", name="documentstatus")
ingestion_status_enum = sa.Enum(
    "queued", "chunking", "embedding", "indexing", "done", "failed", "cancelled", name="ingestionstatus"
)
content_type_enum = sa.Enum(
    "pricing", "faq", "policy", "product_detail", "contact", "general", name="contenttypeenum"
)
channel_enum = sa.Enum("web", "whatsapp", name="channelenum")
message_role_enum = sa.Enum("user", "assistant", "system", name="messagerole")
lead_fsm_state_enum = sa.Enum("idle", "collecting", "confirming", "captured", name="leadfsmstate")
lead_status_enum = sa.Enum("new", "contacted", "converted", "rejected", name="leadstatus")
notification_channel_enum = sa.Enum("email", "webhook", "whatsapp", name="notificationchannel")
notification_status_enum = sa.Enum("pending", "sent", "failed", "bounced", name="notificationstatus")


def upgrade() -> None:
    op.create_table(
        "clients",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=255), nullable=False, unique=True),
        sa.Column("api_key_hash", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("allowed_origins", sa.JSON(), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("bot_tone", sa.String(length=50), nullable=False, server_default="professional"),
        sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("fallback_message", sa.Text(), nullable=False, server_default="Our team will contact you soon."),
        sa.Column("lead_capture_mode", lead_capture_mode_enum, nullable=False, server_default="intent"),
        sa.Column("required_lead_fields", sa.JSON(), nullable=False),
        sa.Column("working_hours", sa.JSON(), nullable=False),
        sa.Column("notification_config", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_clients_slug", "clients", ["slug"], unique=True)
    op.create_index("ix_clients_api_key_hash", "clients", ["api_key_hash"])
    op.create_index("ix_clients_is_active", "clients", ["is_active"])

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("role", role_enum, nullable=False, server_default="viewer"),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("email", "client_id", name="uq_user_email_client"),
    )
    op.create_index("ix_users_email", "users", ["email"])
    op.create_index("ix_users_client_id", "users", ["client_id"])
    op.create_index(
        "uq_user_email_no_client",
        "users",
        ["email"],
        unique=True,
        postgresql_where=sa.text("client_id IS NULL"),
        sqlite_where=sa.text("client_id IS NULL"),
    )

    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(length=255), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"], unique=True)

    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("file_type", sa.String(length=20), nullable=False),
        sa.Column("status", document_status_enum, nullable=False, server_default="pending"),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_documents_client_id", "documents", ["client_id"])
    op.create_index("ix_documents_status", "documents", ["status"])
    op.create_index("ix_documents_uploaded_at", "documents", ["uploaded_at"])
    op.create_index("ix_documents_deleted_at", "documents", ["deleted_at"])
    op.create_index("ix_documents_client_active", "documents", ["client_id", "deleted_at"])
    op.create_index("ix_documents_processing", "documents", ["status", "client_id"])

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("chunk_hash", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("embedding_id", sa.String(length=128), nullable=True),
        sa.Column("embedding_model", sa.String(length=64), nullable=False, server_default="text-embedding-ada-002"),
        sa.Column("section_title", sa.String(length=255), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("content_type", content_type_enum, nullable=False, server_default="general"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_chunk_doc_index"),
    )
    op.create_index("ix_document_chunks_document_id", "document_chunks", ["document_id"])
    op.create_index("ix_document_chunks_client_id", "document_chunks", ["client_id"])
    op.create_index("ix_document_chunks_embedding_id", "document_chunks", ["embedding_id"])
    op.create_index("ix_chunks_content_type", "document_chunks", ["client_id", "content_type"])
    op.create_index("ix_chunks_active", "document_chunks", ["client_id", "deleted_at"])

    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", ingestion_status_enum, nullable=False, server_default="queued"),
        sa.Column("total_chunks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_chunks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
    )
    op.create_index("ix_ingestion_jobs_document_id", "ingestion_jobs", ["document_id"])
    op.create_index("ix_ingestion_jobs_client_id", "ingestion_jobs", ["client_id"])
    op.create_index("ix_ingestion_status", "ingestion_jobs", ["status", "client_id"])

    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", channel_enum, nullable=False, server_default="web"),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("lead_fsm_state", lead_fsm_state_enum, nullable=False, server_default="idle"),
        sa.Column("context_data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_sessions_client_id", "chat_sessions", ["client_id"])
    op.create_index("ix_chat_sessions_external_id", "chat_sessions", ["external_id"])

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.String(length=36), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", message_role_enum, nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tokens_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_messages_session_id", "chat_messages", ["session_id"])

    op.create_table(
        "leads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.String(length=36), sa.ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("requirement", sa.Text(), nullable=False),
        sa.Column("source", channel_enum, nullable=False, server_default="web"),
        sa.Column("status", lead_status_enum, nullable=False, server_default="new"),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_leads_client_id", "leads", ["client_id"])
    op.create_index("ix_leads_session_id", "leads", ["session_id"])
    op.create_index("ix_leads_captured_at", "leads", ["captured_at"])
    op.create_index("ix_leads_updated_at", "leads", ["updated_at"])

    op.create_table(
        "lead_flow_events",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.String(length=36), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", sa.Integer(), sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("from_state", sa.String(length=50), nullable=False),
        sa.Column("to_state", sa.String(length=50), nullable=False),
        sa.Column("field_name", sa.String(length=64), nullable=True),
        sa.Column("field_value", sa.Text(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_lead_flow_events_session_id", "lead_flow_events", ["session_id"])
    op.create_index("ix_lead_flow_events_client_id", "lead_flow_events", ["client_id"])
    op.create_index("ix_lead_flow_events_lead_id", "lead_flow_events", ["lead_id"])
    op.create_index("ix_lfe_client_time", "lead_flow_events", ["client_id", "created_at"])

    op.create_table(
        "intent_decision_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.String(length=36), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message_id", sa.BigInteger(), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("raw_message", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(length=64), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("runner_up", sa.String(length=64), nullable=True),
        sa.Column("runner_up_score", sa.Float(), nullable=True),
        sa.Column("fsm_state_before", sa.String(length=50), nullable=False),
        sa.Column("fsm_state_after", sa.String(length=50), nullable=False),
        sa.Column("classifier_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_intent_decision_logs_session_id", "intent_decision_logs", ["session_id"])
    op.create_index("ix_intent_decision_logs_message_id", "intent_decision_logs", ["message_id"])
    op.create_index("ix_intent_decision_logs_client_id", "intent_decision_logs", ["client_id"])
    op.create_index("ix_intent_client_time", "intent_decision_logs", ["client_id", "created_at"])
    op.create_index("ix_intent_value", "intent_decision_logs", ["intent", "client_id"])

    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", sa.Integer(), sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("session_id", sa.String(length=36), sa.ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("channel", notification_channel_enum, nullable=False),
        sa.Column("recipient", sa.String(length=255), nullable=False),
        sa.Column("template_id", sa.String(length=64), nullable=True),
        sa.Column("status", notification_status_enum, nullable=False, server_default="pending"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("provider_msg_id", sa.String(length=255), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_notification_deliveries_client_id", "notification_deliveries", ["client_id"])
    op.create_index("ix_notification_deliveries_lead_id", "notification_deliveries", ["lead_id"])
    op.create_index("ix_notif_status_sched", "notification_deliveries", ["status", "scheduled_at"])
    op.create_index("ix_notif_client_time", "notification_deliveries", ["client_id", "created_at"])

    op.create_table(
        "retrieval_traces",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.String(length=36), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message_id", sa.BigInteger(), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(length=64), nullable=True),
        sa.Column("fsm_state", sa.String(length=50), nullable=True),
        sa.Column("filters_applied", sa.JSON(), nullable=False),
        sa.Column("chunk_ids", sa.JSON(), nullable=False),
        sa.Column("scores", sa.JSON(), nullable=False),
        sa.Column("top_k", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("retrieval_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_retrieval_traces_session_id", "retrieval_traces", ["session_id"])
    op.create_index("ix_retrieval_traces_message_id", "retrieval_traces", ["message_id"])
    op.create_index("ix_retrieval_traces_client_id", "retrieval_traces", ["client_id"])
    op.create_index("ix_traces_client_time", "retrieval_traces", ["client_id", "created_at"])

    op.create_table(
        "analytics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.String(length=36), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("total_chats", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("leads_captured", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("avg_retrieval_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("intent_breakdowns", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("client_id", "date", name="uq_analytics_client_date"),
    )
    op.create_index("ix_analytics_client_id", "analytics", ["client_id"])


def downgrade() -> None:
    op.drop_index("ix_analytics_client_id", table_name="analytics")
    op.drop_table("analytics")

    op.drop_index("ix_traces_client_time", table_name="retrieval_traces")
    op.drop_index("ix_retrieval_traces_client_id", table_name="retrieval_traces")
    op.drop_index("ix_retrieval_traces_message_id", table_name="retrieval_traces")
    op.drop_index("ix_retrieval_traces_session_id", table_name="retrieval_traces")
    op.drop_table("retrieval_traces")

    op.drop_index("ix_notif_client_time", table_name="notification_deliveries")
    op.drop_index("ix_notif_status_sched", table_name="notification_deliveries")
    op.drop_index("ix_notification_deliveries_lead_id", table_name="notification_deliveries")
    op.drop_index("ix_notification_deliveries_client_id", table_name="notification_deliveries")
    op.drop_table("notification_deliveries")

    op.drop_index("ix_intent_value", table_name="intent_decision_logs")
    op.drop_index("ix_intent_client_time", table_name="intent_decision_logs")
    op.drop_index("ix_intent_decision_logs_client_id", table_name="intent_decision_logs")
    op.drop_index("ix_intent_decision_logs_message_id", table_name="intent_decision_logs")
    op.drop_index("ix_intent_decision_logs_session_id", table_name="intent_decision_logs")
    op.drop_table("intent_decision_logs")

    op.drop_index("ix_lfe_client_time", table_name="lead_flow_events")
    op.drop_index("ix_lead_flow_events_lead_id", table_name="lead_flow_events")
    op.drop_index("ix_lead_flow_events_client_id", table_name="lead_flow_events")
    op.drop_index("ix_lead_flow_events_session_id", table_name="lead_flow_events")
    op.drop_table("lead_flow_events")

    op.drop_index("ix_leads_updated_at", table_name="leads")
    op.drop_index("ix_leads_captured_at", table_name="leads")
    op.drop_index("ix_leads_session_id", table_name="leads")
    op.drop_index("ix_leads_client_id", table_name="leads")
    op.drop_table("leads")

    op.drop_index("ix_chat_messages_session_id", table_name="chat_messages")
    op.drop_table("chat_messages")

    op.drop_index("ix_chat_sessions_external_id", table_name="chat_sessions")
    op.drop_index("ix_chat_sessions_client_id", table_name="chat_sessions")
    op.drop_table("chat_sessions")

    op.drop_index("ix_ingestion_status", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_client_id", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_document_id", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")

    op.drop_index("ix_chunks_active", table_name="document_chunks")
    op.drop_index("ix_chunks_content_type", table_name="document_chunks")
    op.drop_index("ix_document_chunks_embedding_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_client_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_document_id", table_name="document_chunks")
    op.drop_table("document_chunks")

    op.drop_index("ix_documents_processing", table_name="documents")
    op.drop_index("ix_documents_client_active", table_name="documents")
    op.drop_index("ix_documents_deleted_at", table_name="documents")
    op.drop_index("ix_documents_uploaded_at", table_name="documents")
    op.drop_index("ix_documents_status", table_name="documents")
    op.drop_index("ix_documents_client_id", table_name="documents")
    op.drop_table("documents")

    op.drop_index("ix_refresh_tokens_token_hash", table_name="refresh_tokens")
    op.drop_index("ix_refresh_tokens_user_id", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")

    op.drop_index("uq_user_email_no_client", table_name="users")
    op.drop_index("ix_users_client_id", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")

    op.drop_index("ix_clients_is_active", table_name="clients")
    op.drop_index("ix_clients_api_key_hash", table_name="clients")
    op.drop_index("ix_clients_slug", table_name="clients")
    op.drop_table("clients")

    op.execute("DROP TYPE IF EXISTS notificationstatus")
    op.execute("DROP TYPE IF EXISTS notificationchannel")
    op.execute("DROP TYPE IF EXISTS leadstatus")
    op.execute("DROP TYPE IF EXISTS leadfsmstate")
    op.execute("DROP TYPE IF EXISTS messagerole")
    op.execute("DROP TYPE IF EXISTS channelenum")
    op.execute("DROP TYPE IF EXISTS contenttypeenum")
    op.execute("DROP TYPE IF EXISTS ingestionstatus")
    op.execute("DROP TYPE IF EXISTS documentstatus")
    op.execute("DROP TYPE IF EXISTS leadcapturemode")
    op.execute("DROP TYPE IF EXISTS roleenum")
