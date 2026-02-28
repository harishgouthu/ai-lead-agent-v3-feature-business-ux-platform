from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


# ── helpers ──────────────────────────────────────────────────────────────────

def utcnow() -> datetime:
    """Return current UTC time (replaces deprecated datetime.utcnow)."""
    return datetime.now(timezone.utc)


# ── base ─────────────────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


# ── enums ─────────────────────────────────────────────────────────────────────

class RoleEnum(str, enum.Enum):
    admin = "admin"
    owner = "owner"
    viewer = "viewer"


class LeadCaptureMode(str, enum.Enum):
    always = "always"
    intent = "intent"
    disabled = "disabled"


class DocumentStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    ready = "ready"
    failed = "failed"


class ChannelEnum(str, enum.Enum):
    web = "web"
    whatsapp = "whatsapp"


class MessageRole(str, enum.Enum):
    user = "user"
    assistant = "assistant"
    system = "system"


class LeadStatus(str, enum.Enum):
    new = "new"
    contacted = "contacted"
    converted = "converted"
    rejected = "rejected"





class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    email: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
    )

    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)

    role: Mapped[RoleEnum] = mapped_column(
        Enum(RoleEnum),
        default=RoleEnum.viewer,
        nullable=False,
    )

    client_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )

    client: Mapped["Client"] = relationship(back_populates="users")

    __table_args__ = (
        UniqueConstraint("email", "client_id", name="uq_user_email_client"),
    )
class Client(Base):
    __tablename__ = "clients"

    # ── identity ─────────────────────────────────────────────────────────────
    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    # public tenant identifier (used in URLs / widgets)
    slug: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
    )

    # ── security ─────────────────────────────────────────────────────────────
    # store ONLY hashed api key
    api_key_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="",
        index=True,   # fast lookup during API auth
    )

    allowed_origins: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
    )

    # ── bot configuration ─────────────────────────────────────────────────────
    system_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)

    bot_tone: Mapped[str] = mapped_column(
        String(50),
        default="professional",
        nullable=False,
    )

    language: Mapped[str] = mapped_column(
        String(16),
        default="en",
        nullable=False,
    )

    fallback_message: Mapped[str] = mapped_column(
        Text,
        default="Our team will contact you soon.",
        nullable=False,
    )

    # ── lead capture configuration ────────────────────────────────────────────
    lead_capture_mode: Mapped[LeadCaptureMode] = mapped_column(
        Enum(LeadCaptureMode),
        default=LeadCaptureMode.intent,
        nullable=False,
    )

    required_lead_fields: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
    )

    working_hours: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
    )

    notification_config: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
    )

    # ── lifecycle ─────────────────────────────────────────────────────────────
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    # ── relationships (MULTI-TENANT CORE) ─────────────────────────────────────
    users: Mapped[list["User"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    documents: Mapped[list["Document"]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    chat_sessions: Mapped[list["ChatSession"]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    leads: Mapped[list["Lead"]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

from sqlalchemy import Enum, ForeignKey, Index
from sqlalchemy.orm import relationship


class Document(Base):
    __tablename__ = "documents"

    # ── identity ─────────────────────────────────────────────────────────────
    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # tenant ownership (CRITICAL for multi-tenant isolation)
    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ── file metadata ─────────────────────────────────────────────────────────
    filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    file_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    status: Mapped[DocumentStatus] = mapped_column(
        Enum(DocumentStatus),
        default=DocumentStatus.pending,
        nullable=False,
        index=True,
    )

    chunk_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # ── lifecycle timestamps ──────────────────────────────────────────────────
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True,
    )

    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # soft delete (never physically delete knowledge files)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        index=True,
    )

    # ── relationships ─────────────────────────────────────────────────────────
    client: Mapped["Client"] = relationship(
        back_populates="documents",
        passive_deletes=True,
    )

    # ── performance indexes ───────────────────────────────────────────────────
    __table_args__ = (
        # most common query: active docs per tenant
        Index(
            "ix_documents_client_active",
            "client_id",
            "deleted_at",
        ),
        # processing queue lookup
        Index(
            "ix_documents_processing",
            "status",
            "client_id",
        ),
    )

class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    client_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clients.id"), index=True
    )
    channel: Mapped[ChannelEnum] = mapped_column(
        Enum(ChannelEnum), default=ChannelEnum.web
    )
    # FIX 4: nullable for web sessions that have no external platform ID
    external_id: Mapped[str | None] = mapped_column(
        String(255), index=True, nullable=True
    )
    lead_fsm_state: Mapped[str] = mapped_column(String(50), default="IDLE")
    context_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("chat_sessions.id"), index=True
    )
    role: Mapped[MessageRole] = mapped_column(Enum(MessageRole))
    content: Mapped[str] = mapped_column(Text)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    session: Mapped[ChatSession] = relationship(back_populates="messages")


class Lead(Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clients.id"), index=True
    )
    session_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("chat_sessions.id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str] = mapped_column(String(64))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requirement: Mapped[str] = mapped_column(Text)
    source: Mapped[ChannelEnum] = mapped_column(
        Enum(ChannelEnum), default=ChannelEnum.web
    )
    status: Mapped[LeadStatus] = mapped_column(
        Enum(LeadStatus), default=LeadStatus.new
    )
    # FIX 3: index on captured_at for fast date-range queries
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Analytics(Base):
    __tablename__ = "analytics"
    # FIX 2: unique constraint prevents duplicate rows per client per day
    __table_args__ = (
        UniqueConstraint("client_id", "date", name="uq_analytics_client_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clients.id"), index=True
    )
    date: Mapped[date] = mapped_column(Date)
    total_chats: Mapped[int] = mapped_column(Integer, default=0)
    leads_captured: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


