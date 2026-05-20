"""
models.py — Production-grade SQLAlchemy models
Multi-tenant RAG + Lead Capture + Conversion SaaS Platform

Table inventory:
  Core:          User, Client, RefreshToken
  Knowledge:     Document, DocumentChunk, IngestionJob
  Conversation:  ChatSession, ChatMessage
  Lead pipeline: Lead, LeadFlowEvent
  Observability: RetrievalTrace, IntentDecisionLog
  Notifications: NotificationDelivery
  Reporting:     Analytics
"""

from __future__ import annotations
from sqlalchemy import Index, CheckConstraint
import enum
import uuid
from datetime import date, datetime, timezone
from typing import Any


from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    CheckConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


# ── helpers ───────────────────────────────────────────────────────────────────

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


# ── base ──────────────────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


# ═════════════════════════════════════════════════════════════════════════════
# ENUMS
# ═════════════════════════════════════════════════════════════════════════════

class RoleEnum(str, enum.Enum):
    admin  = "admin"
    owner  = "owner"
    viewer = "viewer"


class LeadCaptureMode(str, enum.Enum):
    always   = "always"
    intent   = "intent"
    disabled = "disabled"


class DocumentStatus(str, enum.Enum):
    pending    = "pending"
    processing = "processing"
    ready      = "ready"
    failed     = "failed"


class IngestionStatus(str, enum.Enum):
    queued    = "queued"
    chunking  = "chunking"
    embedding = "embedding"
    indexing  = "indexing"
    done      = "done"
    failed    = "failed"
    cancelled = "cancelled"


class ContentTypeEnum(str, enum.Enum):
    about = "about"                    # Who you are
    product_detail = "product_detail"  # Services / features
    pricing = "pricing"                # Cost / plans
    faq = "faq"                        # Common questions
    policy = "policy"                  # Terms / refund / legal
    contact = "contact"                # Phone / email / support

    # 🔥 HIGH VALUE (add these)
    onboarding = "onboarding"          # How to start / process
    troubleshooting = "troubleshooting"# Support issues
    use_cases = "use_cases"            # Real examples / scenarios
    documents = "documents"
    general = "general"

class ChannelEnum(str, enum.Enum):
    web      = "web"
    whatsapp = "whatsapp"
    telegram = "telegram"


class MessageRole(str, enum.Enum):
    user      = "user"
    assistant = "assistant"
    system    = "system"


class LeadFSMState(str, enum.Enum):
    """FSM states for the lead-capture flow within a chat session."""
    idle       = "IDLE"
    collecting = "COLLECTING"
    confirming = "CONFIRMING"
    captured   = "CAPTURED"
    paused     = "PAUSED"


class LeadStatus(str, enum.Enum):
    new       = "new"
    contacted = "contacted"
    converted = "converted"
    rejected  = "rejected"


class NotificationChannel(str, enum.Enum):
    email    = "email"
    webhook  = "webhook"
    whatsapp = "whatsapp"


class NotificationStatus(str, enum.Enum):
    pending = "pending"
    sent    = "sent"
    failed  = "failed"
    bounced = "bounced"


# ═════════════════════════════════════════════════════════════════════════════
# CORE — User, Client, RefreshToken
# ═════════════════════════════════════════════════════════════════════════════

class User(Base):
    """
    Platform user. Admins have client_id=NULL; owners/viewers are scoped to a client.
    """
    __tablename__ = "users"

    id:              Mapped[int]      = mapped_column(Integer, primary_key=True)
    email:           Mapped[str]      = mapped_column(String(255), nullable=False, index=True)
    hashed_password: Mapped[str]      = mapped_column(String(255), nullable=False)
    role:            Mapped[RoleEnum] = mapped_column(Enum(RoleEnum), default=RoleEnum.viewer, nullable=False)

    client_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("clients.id", ondelete="CASCADE"), nullable=True, index=True
    )

    is_active:  Mapped[bool]     = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    # ── relationships ─────────────────────────────────────────────────────────
    client:         Mapped["Client"]             = relationship(back_populates="users")
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        # Unique per (email, client_id) when client_id is NOT NULL.
        UniqueConstraint("email", "client_id", name="uq_user_email_client"),
        # Partial index for admin rows (client_id IS NULL) — prevents duplicate
        # super-admin emails since NULL != NULL in standard UNIQUE constraints.
        Index(
            "uq_user_email_no_client", "email",
            unique=True,
            postgresql_where="client_id IS NULL",
            sqlite_where="client_id IS NULL",
        ),
    )


class Client(Base):
    """
    A tenant. Every piece of data in the system is scoped to a client.
    """
    __tablename__ = "clients"

    id:   Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)

    # ── security ──────────────────────────────────────────────────────────────
    api_key_hash:    Mapped[str]       = mapped_column(String(255), nullable=False, default="", index=True)
    allowed_origins: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    # ── bot configuration ─────────────────────────────────────────────────────
    system_prompt:    Mapped[str] = mapped_column(Text, default="", nullable=False)
    bot_tone:         Mapped[str] = mapped_column(String(50), default="professional", nullable=False)
    language:         Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    fallback_message: Mapped[str] = mapped_column(
        Text, default="Our team will contact you soon.", nullable=False
    )

    # ── lead capture configuration ────────────────────────────────────────────
    lead_capture_mode:    Mapped[LeadCaptureMode]  = mapped_column(
        Enum(LeadCaptureMode), default=LeadCaptureMode.intent, nullable=False
    )
    required_lead_fields: Mapped[list[str]]         = mapped_column(JSON, default=list, nullable=False)
    working_hours:        Mapped[dict[str, Any]]    = mapped_column(JSON, default=dict, nullable=False)
    notification_config:  Mapped[dict[str, Any]]    = mapped_column(JSON, default=dict, nullable=False)

    # ── lifecycle ─────────────────────────────────────────────────────────────
    is_active:  Mapped[bool]     = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    # ── relationships ─────────────────────────────────────────────────────────
    users: Mapped[list["User"]] = relationship(
        back_populates="client", cascade="all, delete-orphan", passive_deletes=True
    )
    documents: Mapped[list["Document"]] = relationship(
        back_populates="client", cascade="all, delete-orphan", passive_deletes=True
    )
    chat_sessions: Mapped[list["ChatSession"]] = relationship(
        back_populates="client", cascade="all, delete-orphan", passive_deletes=True
    )
    leads: Mapped[list["Lead"]] = relationship(
        back_populates="client", cascade="all, delete-orphan", passive_deletes=True
    )
    notification_deliveries: Mapped[list["NotificationDelivery"]] = relationship(
        back_populates="client", cascade="all, delete-orphan", passive_deletes=True
    )
    whatsapp_integrations: Mapped[list["WhatsAppIntegration"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    telegram_integrations: Mapped[list["TelegramIntegration"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id:         Mapped[int]      = mapped_column(Integer, primary_key=True)
    user_id:    Mapped[int]      = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str]      = mapped_column(String(255), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked:    Mapped[bool]     = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped["User"] = relationship(back_populates="refresh_tokens")


# ═════════════════════════════════════════════════════════════════════════════
# KNOWLEDGE — Document, DocumentChunk, IngestionJob
# ═════════════════════════════════════════════════════════════════════════════

from sqlalchemy import Index, CheckConstraint



class Document(Base):
    """
    A file uploaded by a client. The source-of-truth for the knowledge base.
    Soft-deleted only — never physically removed for audit and re-processing.
    """
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)
    file_url: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    # 🔥 ELITE++: content hash (for deduplication)
    file_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True
    )

    status: Mapped[DocumentStatus] = mapped_column(
        Enum(DocumentStatus),
        default=DocumentStatus.pending,
        nullable=False,
        index=True
    )

    # ✅ Versioning for re-ingestion
    version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False,
        index=True
    )

    # Denormalised counter — canonical count lives in document_chunks
    chunk_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True
    )

    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        index=True
    )

    # ── relationships ─────────────────────────────────────────
    client: Mapped["Client"] = relationship(
        back_populates="documents",
        passive_deletes=True
    )

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    ingestion_jobs: Mapped[list["IngestionJob"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True
    )


    __table_args__ = (

        Index(
            "uq_client_file_hash_active",
            "client_id",
            "file_hash",
            unique=True,
            postgresql_where=(deleted_at.is_(None))
        ),

        Index("ix_documents_client_active", "client_id", "deleted_at"),

        Index("ix_documents_processing", "status", "client_id"),
        Index("ix_documents_file_url", "file_url"),
        CheckConstraint(
            "status IN ('pending','processing','ready','failed')",
            name="ck_document_status_valid"
        ),
    )

class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    document_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # 🔴 NEW: CRITICAL (prevents mixing old/new embeddings)
    document_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        index=True,
    )

    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)

    chunk_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    retry_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        index=True
    )

    token_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    embedding_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )

    embedding_model: Mapped[str] = mapped_column(
        String(64),
        default="all-MiniLM-L6-v2",
        nullable=False,
    )

    embedding_status: Mapped[str] = mapped_column(
        String(16),
        default="pending",
        nullable=False,
        index=True,
    )

    index_version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False,
        index=True,
    )

    # 🟡 OPTIONAL (future vector DB scaling)
    vector_namespace: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True
    )

    embedding_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    section_title: Mapped[str | None] = mapped_column(String(255))
    page_number: Mapped[int | None] = mapped_column(Integer)

    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)

    content_type: Mapped[ContentTypeEnum] = mapped_column(
        Enum(ContentTypeEnum),
        default=ContentTypeEnum.general,
        nullable=False,
    )

    processing_error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )

    document: Mapped["Document"] = relationship(
        back_populates="chunks",
        passive_deletes=True,
    )

    __table_args__ = (

        # 🔴 UPDATED: include document_version (CRITICAL FIX)
        UniqueConstraint(
            "document_id",
            "chunk_index",
            "index_version",
            "document_version",
            name="uq_doc_chunk_position_version",
        ),

        CheckConstraint(
            "embedding_status IN ('pending','indexed','failed')",
            name="ck_embedding_status_valid"
        ),

        # ✅ Prevent duplicate chunks (active only)
        Index(
            "uq_doc_chunk_hash_active",
            "document_id",
            "chunk_hash",
            unique=True,
            postgresql_where=(deleted_at.is_(None)),
        ),

        # ✅ Retrieval optimization
        Index(
            "ix_chunks_retrieval",
            "client_id",
            "embedding_id",
            postgresql_where=(deleted_at.is_(None)),
        ),

        Index("ix_chunks_content_type", "client_id", "content_type"),
        Index("ix_chunks_active", "client_id", "deleted_at"),

        Index(
            "ix_chunks_type_active",
            "client_id",
            "content_type",
            "deleted_at",
        ),

        Index("ix_chunks_embedding_status", "client_id", "embedding_status"),

        # 🔥 UPDATED: include document_version
        Index(
            "ix_chunks_version",
            "client_id",
            "index_version",
            "document_version"
        ),
    )


class IngestionJob(Base):
    """
    Tracks the async ingestion pipeline: upload -> chunk -> embed -> index.
    Supports retries, progress reporting, and worker-level debugging.
    One document may have multiple jobs (e.g. after re-ingestion on model change).
    """

    __tablename__ = "ingestion_jobs"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=new_uuid
    )

    document_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    status: Mapped[IngestionStatus] = mapped_column(
        Enum(IngestionStatus),
        default=IngestionStatus.queued,
        nullable=False,
        index=True,
    )

    # 🔴 NEW: idempotency protection (CRITICAL)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True
    )

    total_chunks: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    processed_chunks: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    # ✅ Retry tracking
    attempt: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    max_attempts: Mapped[int] = mapped_column(
        Integer,
        default=3,
        nullable=False
    )

    last_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    # ✅ Retry scheduling
    next_retry_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    # ✅ Priority queue
    priority: Mapped[int] = mapped_column(
        Integer,
        default=5,
        nullable=False,
        index=True,
    )

    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    worker_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )

    # ── relationships ─────────────────────────────────────────────────────────
    document: Mapped["Document"] = relationship(
        back_populates="ingestion_jobs",
        passive_deletes=True
    )

    # ── constraints & indexes ─────────────────────────────────────────────────
    __table_args__ = (

        # ✅ Prevent invalid progress
        CheckConstraint(
            "processed_chunks <= total_chunks",
            name="ck_processed_le_total"
        ),

        # 🔴 NEW: prevent duplicate idempotent jobs
        Index(
            "uq_ingestion_idempotency",
            "idempotency_key",
            unique=True,
            postgresql_where="idempotency_key IS NOT NULL"
        ),

        Index(
            "uq_active_ingestion_job",
            "document_id",
            unique=True,
            postgresql_where="status IN ('queued','chunking','embedding','indexing')"
        ),
        # ⚠️ OPTIONAL (use ONLY if not using partial index below)
        # Prevent multiple active jobs per document
        # UniqueConstraint(
        #     "document_id",
        #     "status",
        #     name="uq_active_ingestion_job"
        # ),

        # ✅ Fast worker queries
        Index("ix_ingestion_status_client", "status", "client_id"),

        # ✅ Retry scheduler
        Index("ix_ingestion_retry", "status", "next_retry_at"),

        # ✅ Priority queue
        Index("ix_ingestion_priority", "priority", "queued_at"),
    )

# ═════════════════════════════════════════════════════════════════════════════
# CONVERSATION — ChatSession, ChatMessage
# ═════════════════════════════════════════════════════════════════════════════

class ChatSession(Base):
    """
    One continuous conversation with a visitor.
    lead_fsm_state is a denormalised cache — LeadFlowEvent is the source of truth.
    """
    __tablename__ = "chat_sessions"

    id:        Mapped[str]         = mapped_column(String(36), primary_key=True, default=new_uuid)
    client_id: Mapped[str]         = mapped_column(
        String(36), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel:     Mapped[ChannelEnum]  = mapped_column(Enum(ChannelEnum), default=ChannelEnum.web, nullable=False)
    external_id: Mapped[str] = mapped_column(
        String(255),
        index=True,
        nullable=False
    )

    lead_fsm_state: Mapped[LeadFSMState]   = mapped_column(
        Enum(LeadFSMState), default=LeadFSMState.idle, nullable=False
    )
    context_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    created_at:     Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    # ── relationships ─────────────────────────────────────────────────────────
    client:   Mapped["Client"]            = relationship(back_populates="chat_sessions", passive_deletes=True)
    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )
    retrieval_traces:     Mapped[list["RetrievalTrace"]]     = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )
    intent_decision_logs: Mapped[list["IntentDecisionLog"]]  = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )
    lead_flow_events: Mapped[list["LeadFlowEvent"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        UniqueConstraint(
            "client_id",
            "channel",
            "external_id",
            name="uq_chat_sessions_client_channel_external",
        ),
    )



class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True
    )

    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    role: Mapped[MessageRole] = mapped_column(
        Enum(MessageRole),
        nullable=False,
        index=True,
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    tokens_used: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    # 🔴 NEW: idempotency protection (CRITICAL)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True
    )

    # ── relationships ─────────────────────────────────────────────────────────
    session: Mapped["ChatSession"] = relationship(
        back_populates="messages",
        passive_deletes=True,
    )

    retrieval_traces: Mapped[list["RetrievalTrace"]] = relationship(
        back_populates="message",
        passive_deletes=True,
    )

    intent_decision_logs: Mapped[list["IntentDecisionLog"]] = relationship(
        back_populates="message",
        passive_deletes=True,
    )

    # ── indexes & constraints ─────────────────────────────────────────────────
    __table_args__ = (

        # 🔥 Fast chat history retrieval
        Index(
            "ix_chat_messages_session_time",
            "session_id",
            "created_at"
        ),

        # ✅ Role filtering
        Index(
            "ix_chat_messages_role",
            "role"
        ),

        # ✅ Combined optimization
        Index(
            "ix_chat_messages_session_role",
            "session_id",
            "role"
        ),

        # 🔴 NEW: prevent duplicate messages (idempotency safe)
        Index(
            "uq_chat_messages_idempotency",
            "idempotency_key",
            unique=True
        ),

        # ✅ Safety
        CheckConstraint(
            "tokens_used >= 0",
            name="ck_tokens_non_negative"
        ),
    )

# ═════════════════════════════════════════════════════════════════════════════
# LEAD PIPELINE — Lead, LeadFlowEvent
# ═════════════════════════════════════════════════════════════════════════════
class Lead(Base):
    """
    A captured business lead (CRM-grade).
    Unique per (client_id, phone).
    """

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    session_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # 🔥 CORE DATA
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    phone: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True
    )

    email: Mapped[str | None] = mapped_column(String(255), nullable=True)

    requirement: Mapped[str] = mapped_column(Text, nullable=False)

    # 🔥 SOURCE TRACKING
    source: Mapped[ChannelEnum] = mapped_column(
        Enum(ChannelEnum),
        default=ChannelEnum.web,
        nullable=False
    )

    # 🔥 CRM STATUS
    status: Mapped[LeadStatus] = mapped_column(
        Enum(LeadStatus),
        default=LeadStatus.new,
        nullable=False,
        index=True
    )

    # 🔥 NEW: repeat lead flag (optional but useful)
    is_repeat: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False
    )

    # 🔥 NEW: last interaction message
    last_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )
    # 🔥 AI LEAD INTELLIGENCE (NEW)
    lead_type: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        index=True
    )

    lead_score: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        index=True
    )

    # 🔥 TIMESTAMPS
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
        index=True
    )

    # 🔥 OPTIONAL NOTES
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ── relationships ─────────────────────────────────────────────────────────
    client: Mapped["Client"] = relationship(
        back_populates="leads",
        passive_deletes=True
    )

    flow_events: Mapped[list["LeadFlowEvent"]] = relationship(
        back_populates="lead"
    )

    notification_deliveries: Mapped[list["NotificationDelivery"]] = relationship(
        back_populates="lead"
    )

    __table_args__ = (
        # 🔥 UNIQUE (KEEP SAME)
        UniqueConstraint(
            "client_id",
            "phone",
            name="uq_leads_client_phone"
        ),

        # 🔥 EXISTING INDEXES
        Index("ix_leads_phone", "phone"),
        Index("ix_leads_status", "status"),

        # 🔥 NEW INDEXES (ADD THESE)
        Index("ix_leads_lead_type", "lead_type"),
        Index("ix_leads_lead_score", "lead_score"),
    )

class LeadFlowEvent(Base):
    __tablename__ = "lead_flow_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    lead_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # 🔥 IMPROVED CLASSIFICATION
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)

    event_category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="fsm"
    )

    from_state: Mapped[str] = mapped_column(String(50), nullable=False)
    to_state:   Mapped[str] = mapped_column(String(50), nullable=False)

    # 🔥 FIELD TRACKING
    field_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    field_value: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 🔥 NEW: repeat tracking
    is_repeat: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False
    )

    # 🔥 NEW: raw message snapshot
    message_snapshot: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    payload: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    # ── relationships ─────────────────────────────────────────
    session: Mapped["ChatSession"] = relationship(back_populates="lead_flow_events")
    lead: Mapped["Lead | None"] = relationship(back_populates="flow_events")

    __table_args__ = (
        Index("ix_lfe_client_time", "client_id", "created_at"),
        Index("ix_lfe_lead_time", "lead_id", "created_at"),
    )
# ═════════════════════════════════════════════════════════════════════════════
# OBSERVABILITY — RetrievalTrace, IntentDecisionLog
# ═════════════════════════════════════════════════════════════════════════════

class RetrievalTrace(Base):
    """
    Records every FAISS/vector-search call with filters applied, chunks returned,
    and latency. Used for retrieval quality tuning and cross-tenant isolation audits.
    """
    __tablename__ = "retrieval_traces"

    id:         Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    message_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )

    query_text:      Mapped[str]            = mapped_column(Text, nullable=False)
    intent:          Mapped[str | None]     = mapped_column(String(64), nullable=True)
    fsm_state:       Mapped[str | None]     = mapped_column(String(50), nullable=True)
    filters_applied: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    # Parallel lists: chunk_ids[i] scored scores[i].
    chunk_ids:    Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    scores:       Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    top_k:        Mapped[int]       = mapped_column(Integer, default=5, nullable=False)
    retrieval_ms: Mapped[int]       = mapped_column(Integer, default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True
    )
    # ── relationships ─────────────────────────────────────────────────────────
    session: Mapped["ChatSession"] = relationship(back_populates="retrieval_traces")
    message: Mapped["ChatMessage"] = relationship(back_populates="retrieval_traces")

    __table_args__ = (
        Index("ix_traces_client_time", "client_id", "created_at"),
    )


class IntentDecisionLog(Base):
    """
    Logs every intent-classifier call: raw input, predicted intent, confidence,
    runner-up, and FSM before/after state. Primary dataset for classifier retraining.
    """
    __tablename__ = "intent_decision_logs"

    id:         Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    message_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )

    raw_message:     Mapped[str]          = mapped_column(Text, nullable=False)
    intent:          Mapped[str]          = mapped_column(String(64), nullable=False)
    confidence:      Mapped[float]        = mapped_column(Float, nullable=False)
    runner_up:       Mapped[str | None]   = mapped_column(String(64), nullable=True)
    runner_up_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    fsm_state_before: Mapped[str] = mapped_column(String(50), nullable=False)
    fsm_state_after:  Mapped[str] = mapped_column(String(50), nullable=False)
    classifier_ms:    Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True
    )
    # ── relationships ─────────────────────────────────────────────────────────
    session: Mapped["ChatSession"] = relationship(back_populates="intent_decision_logs")
    message: Mapped["ChatMessage"] = relationship(back_populates="intent_decision_logs")

    __table_args__ = (
        Index("ix_intent_client_time", "client_id", "created_at"),
        Index("ix_intent_value",       "intent", "client_id"),
    )


# ═════════════════════════════════════════════════════════════════════════════
# NOTIFICATIONS — NotificationDelivery
# ═════════════════════════════════════════════════════════════════════════════

class NotificationDelivery(Base):
    """
    Tracks every outbound notification (email / webhook / WhatsApp alert).
    Supports retry tracking, provider response audit, and delivery status.
    """
    __tablename__ = "notification_deliveries"

    id:        Mapped[int]       = mapped_column(BigInteger, primary_key=True)
    client_id: Mapped[str]       = mapped_column(
        String(36), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("leads.id", ondelete="SET NULL"), nullable=True, index=True
    )
    session_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True
    )

    channel:     Mapped[NotificationChannel] = mapped_column(Enum(NotificationChannel), nullable=False)
    recipient:   Mapped[str]                 = mapped_column(String(255), nullable=False)
    template_id: Mapped[str | None]          = mapped_column(String(64), nullable=True)

    status:     Mapped[NotificationStatus] = mapped_column(
        Enum(NotificationStatus), default=NotificationStatus.pending, nullable=False
    )
    attempt:    Mapped[int]        = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    provider_msg_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    http_status:     Mapped[int | None] = mapped_column(Integer, nullable=True)

    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at:      Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at:   Mapped[datetime]        = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at:   Mapped[datetime]        = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    # ── relationships ─────────────────────────────────────────────────────────
    client: Mapped["Client"]      = relationship(back_populates="notification_deliveries", passive_deletes=True)
    lead:   Mapped["Lead | None"] = relationship(back_populates="notification_deliveries")

    __table_args__ = (
        Index("ix_notif_status_sched", "status", "scheduled_at"),
        Index("ix_notif_client_time",  "client_id", "created_at"),
    )


# ═════════════════════════════════════════════════════════════════════════════
# REPORTING — Analytics
# ═════════════════════════════════════════════════════════════════════════════

class Analytics(Base):
    """
    Daily rolled-up metrics per client.
    Safe for upsert: INSERT ... ON CONFLICT (client_id, date) DO UPDATE SET ...
    Always set updated_at explicitly in raw SQL upserts (onupdate won't fire).
    """
    __tablename__ = "analytics"

    id:        Mapped[int]  = mapped_column(Integer, primary_key=True)
    client_id: Mapped[str]  = mapped_column(
        String(36), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)

    total_chats:    Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    leads_captured: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens:   Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Extended metrics.
    avg_retrieval_ms:  Mapped[int]            = mapped_column(Integer, default=0, nullable=False)
    intent_breakdowns: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("client_id", "date", name="uq_analytics_client_date"),
    )


from sqlalchemy import Index, ForeignKey

class FailedJob(Base):
    __tablename__ = "failed_jobs"

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True
    )

    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("ingestion_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    error: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    retry_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    next_retry_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    # 🔴 NEW: relationship (IMPORTANT)
    job: Mapped["IngestionJob"] = relationship(
        passive_deletes=True
    )

    __table_args__ = (

        Index("ix_failed_jobs_client_time", "client_id", "created_at"),
        Index("ix_failed_jobs_job_id", "job_id"),

        # ✅ Retry worker optimization
        Index("ix_failed_jobs_retry", "next_retry_at"),

        # 🔴 NEW: prevent duplicate failure spam
        Index(
            "ix_failed_jobs_unique_active",
            "job_id",
            "retry_count",
            unique=True
        ),
    )


class RateLimitLog(Base):
    __tablename__ = "rate_limit_logs"

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    ip_address: Mapped[str] = mapped_column(
        String(64),
        index=True
    )

    request_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True
    )

    __table_args__ = (
        Index("ix_rate_limit_lookup", "client_id", "ip_address", "window_start"),
    )



class WhatsAppIntegration(Base):
    __tablename__ = "whatsapp_integrations"

    id = mapped_column(Integer, primary_key=True)

    client_id = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    phone_number_id = mapped_column(
        String(255),
        nullable=False,
        unique=True
    )

    whatsapp_business_account_id = mapped_column(
        String(255),
        nullable=False
    )

    business_phone_number = mapped_column(
        String(30),
        nullable=False
    )

    encrypted_access_token = mapped_column(
        Text,
        nullable=False
    )

    token_expires_at = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    webhook_verify_token = mapped_column(
        String(255),
        nullable=True
    )

    webhook_status = mapped_column(
        String(50),
        default="pending"
    )

    business_name = mapped_column(
        String(255),
        nullable=True
    )

    display_name = mapped_column(
        String(255),
        nullable=True
    )

    # 🔥 NEW FIELD: where to send lead notifications (owner/admin)
    owner_phone_number = mapped_column(
        String(30),
        nullable=True,
        index=True
    )

    # 🔥 OPTIONAL (FUTURE): support multiple admins
    notification_numbers = mapped_column(
        JSON,
        default=list,
        nullable=False
    )

    is_active = mapped_column(
        Boolean,
        default=True
    )

    created_at = mapped_column(
        DateTime(timezone=True),
        default=utcnow
    )

    updated_at = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow
    )

    client: Mapped["Client"] = relationship(
        back_populates="whatsapp_integrations"
    )

    __table_args__ = (

        # ✅ Prevent same business number under same client
        UniqueConstraint(
            "client_id",
            "business_phone_number",
            name="uq_client_whatsapp_number"
        ),

        # ✅ Fast webhook lookup
        Index(
            "ix_whatsapp_phone_number_id",
            "phone_number_id"
        ),

        # 🔥 NEW: fast notification lookup
        Index(
            "ix_whatsapp_owner_phone",
            "owner_phone_number"
        ),

        # ✅ Optional: enforce one WABA per client
        UniqueConstraint(
            "client_id",
            "whatsapp_business_account_id",
            name="uq_client_waba"
        ),
    )



class TelegramIntegration(Base):
    __tablename__ = "telegram_integrations"

    id = mapped_column(Integer, primary_key=True)

    client_id = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    encrypted_bot_token = mapped_column(Text, nullable=False)  # 🔐 secure
    bot_username = mapped_column(String(255))

    # 🔥 NEW FIELD: store bot owner's Telegram chat_id
    owner_chat_id = mapped_column(
        String(64),
        nullable=True,
        index=True
    )

    is_active = mapped_column(Boolean, default=True)

    created_at = mapped_column(DateTime(timezone=True), default=utcnow)

    client: Mapped["Client"] = relationship(
        back_populates="telegram_integrations"
    )

    __table_args__ = (
        UniqueConstraint("client_id", "bot_username", name="uq_client_telegram_bot"),

        Index("ix_telegram_bot_token", "encrypted_bot_token"),

        # 🔥 optional but useful for fast lookup
        Index("ix_telegram_owner_chat_id", "owner_chat_id"),
    )
