"""
models.py — Production-grade SQLAlchemy Models
Multi-tenant RAG + Lead Capture + Guided Flow + CRM SaaS Platform

Table Inventory

Core                : User, Client, RefreshToken
Knowledge           : Document, DocumentChunk, IngestionJob
Conversation        : ChatSession, ChatMessage
Guided Flow         : ChatFlowTemplate, ChatFlowSession
Business Templates  : BusinessTemplate
Lead Pipeline       : Lead, LeadFlowEvent
Observability       : RetrievalTrace, IntentDecisionLog
Integrations        : WhatsAppIntegration, TelegramIntegration
Notifications       : NotificationDelivery
Reporting           : Analytics
Operations          : FailedJob, RateLimitLog
"""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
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
    text,
)

from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
)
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

class BusinessCategory(str, enum.Enum):
    education = "education"
    hospital = "hospital"
    real_estate = "real_estate"
    automobile = "automobile"
    electronics = "electronics"
    jewellery = "jewellery"
    supermarket = "supermarket"
    custom = "custom"

class MessageRole(str, enum.Enum):
    user      = "user"
    assistant = "assistant"
    system    = "system"





class LeadFSMState(str, enum.Enum):
    idle       = "idle"
    collecting = "collecting"
    confirming = "confirming"
    captured   = "captured"
    paused     = "paused"


class LeadStatus(str, enum.Enum):
    new = "new"
    contacted = "contacted"
    qualified = "qualified"
    demo_scheduled = "demo_scheduled"
    proposal_sent = "proposal_sent"
    converted = "converted"
    lost = "lost"
    rejected = "rejected"  # keep for backward compatibility

class LeadType(str, enum.Enum):
    hot = "hot"
    warm = "warm"
    cold = "cold"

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
        UniqueConstraint(
            "email",
            "client_id",
            name="uq_user_email_client"
        ),

        Index(
            "uq_user_email_no_client",
            "email",
            unique=True,
            postgresql_where=text("client_id IS NULL"),
        ),
    )
class Client(Base):
    """
    A tenant. Every piece of data in the system is scoped to a client.
    """
    __tablename__ = "clients"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=new_uuid
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    slug: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    # ─────────────────────────────────────────────────────────────
    # SECURITY
    # ─────────────────────────────────────────────────────────────

    api_key_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="",
        index=True
    )

    allowed_origins: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )

    # ─────────────────────────────────────────────────────────────
    # BUSINESS PROFILE (NEW)
    # ─────────────────────────────────────────────────────────────

    business_category: Mapped[BusinessCategory] = mapped_column(
        Enum(BusinessCategory),
        default=BusinessCategory.custom,
        nullable=False,
        index=True,
    )

    business_phone: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True
    )

    business_email: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    website_url: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    logo_url: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    theme_color: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True
    )
    # ─────────────────────────────────────────────────────────────
    # BUSINESS TEMPLATE
    # ─────────────────────────────────────────────────────────────

    # ─────────────────────────────────────────────────────────────
    # LANGUAGE CONFIGURATION (NEW)
    # ─────────────────────────────────────────────────────────────

    language: Mapped[str] = mapped_column(
        String(16),
        default="en",
        nullable=False
    )

    supported_languages: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )

    # Example:
    # ["en", "te", "hi"]

    # ─────────────────────────────────────────────────────────────
    # BOT CONFIGURATION
    # ─────────────────────────────────────────────────────────────

    system_prompt: Mapped[str] = mapped_column(
        Text,
        default="",
        nullable=False
    )

    bot_tone: Mapped[str] = mapped_column(
        String(50),
        default="professional",
        nullable=False
    )

    fallback_message: Mapped[str] = mapped_column(
        Text,
        default="Our team will contact you soon.",
        nullable=False
    )
    llm_settings: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
    )
    # ─────────────────────────────────────────────────────────────
    # QUICK ACTIONS (NEW)
    # ─────────────────────────────────────────────────────────────

    quick_actions: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )

    # Example:
    # ["Courses", "Admissions", "Fees", "Talk to Counselor"]

    # ─────────────────────────────────────────────────────────────
    # LEAD CAPTURE
    # ─────────────────────────────────────────────────────────────

    lead_capture_mode: Mapped[LeadCaptureMode] = mapped_column(
        Enum(LeadCaptureMode),
        default=LeadCaptureMode.intent,
        nullable=False
    )

    required_lead_fields: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )

    # Example:
    # ["name", "phone", "course"]

    working_hours: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )

    notification_config: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )

    # ─────────────────────────────────────────────────────────────
    # LIFECYCLE
    # ─────────────────────────────────────────────────────────────

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        index=True,
    )
    # ─────────────────────────────────────────────────────────────
    # RELATIONSHIPS
    # ─────────────────────────────────────────────────────────────

    users: Mapped[list["User"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    documents: Mapped[list["Document"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    chat_sessions: Mapped[list["ChatSession"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    chat_flow_templates: Mapped[list["ChatFlowTemplate"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    leads: Mapped[list["Lead"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    notification_deliveries: Mapped[list["NotificationDelivery"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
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
    analytics: Mapped[list["Analytics"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    structured_options: Mapped[list["ClientStructuredOption"]] = relationship(
        passive_deletes=True,
    )
    dynamic_source_definitions: Mapped[
        list["DynamicSourceDefinition"]
    ] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    business_templates = relationship(
        "BusinessTemplate",
        back_populates="client",
        cascade="all, delete-orphan",
    )
    __table_args__ = (

        Index(
            "uq_client_slug_active",
            "slug",
            unique=True,
            postgresql_where=text(
                "deleted_at IS NULL"
            ),
        ),

        Index(
            "ix_client_business_category",
            "business_category",
        ),

        Index(
            "ix_client_active_lookup",
            "is_active",
            "deleted_at",
        ),
    )


class BusinessTemplate(Base):
    """
    Reusable industry template.
    Used during client onboarding and chatbot configuration.

    Fields added:
    - conversation_mode     → guided / open / hybrid
    - greeting_message      → business specific welcome message
    - lead_trigger_message  → message when transitioning to lead capture
    - post_lead_message     → message after lead captured
    - fallback_message      → when bot doesn't know answer
    - qualification_questions → what to ask per business type
    - intent_keywords       → what triggers lead flow per business
    """

    __tablename__ = "business_templates"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True
    )

    category: Mapped[BusinessCategory] = mapped_column(
        Enum(BusinessCategory),
        nullable=False,
        index=True
    )

    display_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    # ─────────────────────────────────────────────────────────────
    # CONVERSATION MODE
    # ─────────────────────────────────────────────────────────────

    conversation_mode: Mapped[str] = mapped_column(
        String(20),
        default="hybrid",  # guided / open / hybrid
        nullable=False
    )

    # ─────────────────────────────────────────────────────────────
    # GUIDED MENU
    # ─────────────────────────────────────────────────────────────

    quick_actions: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Example real_estate:
    # ["Buy Property", "Sell Property", "Rental", "Get Callback"]
    # Example hospital:
    # ["Book Appointment", "Find Doctor", "Emergency", "Get Callback"]
    # Example education:
    # ["Courses", "Admissions", "Fees", "Get Callback"]

    # ─────────────────────────────────────────────────────────────
    # MESSAGES (NEW)
    # ─────────────────────────────────────────────────────────────

    greeting_message: Mapped[str] = mapped_column(
        Text,
        default="Hello! How can I help you today?",
        nullable=False
    )
    # Example real_estate:
    # "నమస్కారం! 🏠 Welcome to {business_name}. How can I help you?"
    # Example hospital:
    # "నమస్కారం! 🏥 Welcome to {business_name}. How can I assist you?"

    lead_trigger_message: Mapped[str] = mapped_column(
        Text,
        default="Let me connect you with our team!",
        nullable=False
    )
    # Example real_estate:
    # "Great! Let me connect you with our property expert 🏠"
    # Example hospital:
    # "Let me help you book an appointment 🏥"

    post_lead_message: Mapped[str] = mapped_column(
        Text,
        default="Thank you! Our team will contact you shortly.",
        nullable=False
    )
    # Example real_estate:
    # "ధన్యవాదాలు! Our team will contact you within 24 hours 🙏"
    # Example hospital:
    # "ధన్యవాదాలు! Our team will confirm your appointment shortly"

    fallback_message: Mapped[str] = mapped_column(
        Text,
        default="I don't have that information. Let me connect you with our team.",
        nullable=False
    )

    # ─────────────────────────────────────────────────────────────
    # QUALIFICATION FLOW (NEW)
    # ─────────────────────────────────────────────────────────────

    qualification_questions: Mapped[list[dict]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Example real_estate:
    # [
    #   {"step": 1, "field": "intent",         "question": "Buy or Sell?",
    #    "options": ["Buy", "Sell", "Rent"]},
    #   {"step": 2, "field": "property_type",  "question": "Property type?",
    #    "options": ["2BHK", "3BHK", "Villa", "Plot"]},
    #   {"step": 3, "field": "budget",         "question": "Budget range?",
    #    "options": ["< 30L", "30-50L", "50L-1Cr", "> 1Cr"]},
    #   {"step": 4, "field": "location",       "question": "Preferred location?",
    #    "options": ["Kakinada", "Vijayawada", "Hyderabad", "Other"]}
    # ]
    #
    # Example hospital:
    # [
    #   {"step": 1, "field": "dept",           "question": "Which department?",
    #    "options": ["General", "Cardiology", "Ortho", "Gynecology"]},
    #   {"step": 2, "field": "appointment_date","question": "Preferred date?",
    #    "options": [], "input_type": "date"}
    # ]
    #
    # Example education:
    # [
    #   {"step": 1, "field": "course",         "question": "Which course?",
    #    "options": ["B.Tech", "MBA", "MCA", "Other"]},
    #   {"step": 2, "field": "intake",         "question": "Intake year?",
    #    "options": ["2025", "2026"]}
    # ]

    # ─────────────────────────────────────────────────────────────
    # INTENT KEYWORDS (NEW)
    # ─────────────────────────────────────────────────────────────

    intent_keywords: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Example real_estate:
    # ["buy", "sell", "rent", "2bhk", "3bhk", "villa",
    #  "plot", "site visit", "price", "callback"]
    #
    # Example hospital:
    # ["appointment", "doctor", "consult", "emergency",
    #  "op", "checkup", "blood test"]
    #
    # Example education:
    # ["admission", "course", "fees", "scholarship",
    #  "hostel", "placement", "apply"]

    # ─────────────────────────────────────────────────────────────
    # LEAD FIELDS
    # ─────────────────────────────────────────────────────────────

    required_lead_fields: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Example real_estate : ["name", "phone"]
    # Example hospital    : ["name", "phone", "department"]
    # Example education   : ["name", "phone", "course"]

    # ─────────────────────────────────────────────────────────────
    # LANGUAGE
    # ─────────────────────────────────────────────────────────────

    supported_languages: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # ["en", "te", "hi", "ta", "kn"]

    # ─────────────────────────────────────────────────────────────
    # BOT BEHAVIOR
    # ─────────────────────────────────────────────────────────────

    default_system_prompt: Mapped[str] = mapped_column(
        Text,
        default="",
        nullable=False
    )

    bot_tone: Mapped[str] = mapped_column(
        String(50),
        default="professional",  # professional / friendly / formal
        nullable=False
    )

    # ─────────────────────────────────────────────────────────────
    # LIFECYCLE
    # ─────────────────────────────────────────────────────────────

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True
    )

    client_id = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    is_system_template = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        index=True,
    )

    is_default = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    display_order = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )
    client = relationship(
        "Client",
        back_populates="business_templates",
    )
    flows = relationship(
        "ChatFlowTemplate",
        back_populates="business_template",
        cascade="all, delete-orphan",
    )
    # ─────────────────────────────────────────────────────────────
    # CONSTRAINTS
    # ─────────────────────────────────────────────────────────────

    __table_args__ = (
        CheckConstraint(
            "conversation_mode IN ('guided', 'open', 'hybrid')",
            name="ck_business_template_conversation_mode"
        ),
        CheckConstraint(
            "bot_tone IN ('professional', 'friendly', 'formal')",
            name="ck_business_template_bot_tone"
        ),
        Index(
            "ix_business_template_category_active",
            "category",
            "is_active"
        ),
        Index(
            "ix_business_template_active_deleted",
            "is_active",
            "deleted_at"
        ),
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
class DynamicSourceDefinition(Base):
    """
    Defines a dynamic source that can be used inside
    ChatFlowTemplate step definitions.

    Example
    -------
    dynamic_source = "departments"

    aliases:
        Departments
        Medical Departments
        Specialties

    Used by:

    ChatFlowTemplate
        ↓
    StructuredOptionExtractor
        ↓
    ClientStructuredOption
    """

    __tablename__ = "dynamic_source_definitions"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    # ─────────────────────────────────────────────
    # TENANCY
    # ─────────────────────────────────────────────

    client_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # NULL = system definition
    # value = client-specific definition

    # ─────────────────────────────────────────────
    # SOURCE CONFIG
    # ─────────────────────────────────────────────

    source_key: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    # departments
    # courses
    # campuses
    # insurance_plans

    display_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    aliases: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
    )

    extraction_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    is_system: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        index=True,
    )

    priority: Mapped[int] = mapped_column(
        Integer,
        default=100,
        nullable=False,
    )

    # ─────────────────────────────────────────────
    # SOFT DELETE
    # ─────────────────────────────────────────────

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        index=True,
    )

    # ─────────────────────────────────────────────
    # TIMESTAMPS
    # ─────────────────────────────────────────────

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

    # ─────────────────────────────────────────────
    # RELATIONSHIPS
    # ─────────────────────────────────────────────

    client: Mapped["Client | None"] = relationship(
        back_populates="dynamic_source_definitions",
        foreign_keys=[client_id],
    )

    # ─────────────────────────────────────────────
    # CONSTRAINTS & INDEXES
    # ─────────────────────────────────────────────

    __table_args__ = (

        CheckConstraint(
            "length(source_key) > 0",
            name="ck_dynamic_source_key_not_empty",
        ),

        CheckConstraint(
            "priority >= 0",
            name="ck_dynamic_source_priority_non_negative",
        ),

        # Client-specific definitions
        Index(
            "uq_dynamic_source_active",
            "client_id",
            "source_key",
            unique=True,
            postgresql_where=text(
                "deleted_at IS NULL"
            ),
        ),

        # System definitions
        Index(
            "uq_system_dynamic_source_active",
            "source_key",
            unique=True,
            postgresql_where=text(
                "deleted_at IS NULL "
                "AND is_system = TRUE"
            ),
        ),

        Index(
            "ix_dynamic_source_lookup",
            "source_key",
            "deleted_at",
        ),

        Index(
            "ix_dynamic_source_client_lookup",
            "client_id",
            "source_key",
            "deleted_at",
        ),

        Index(
            "ix_dynamic_source_enabled",
            "extraction_enabled",
            "deleted_at",
        ),
    )

class ClientStructuredOption(Base):
    """
    Structured options extracted from client documents.

    Used by guided chat flows to resolve dynamic_source values.

    Examples
    --------
    departments:
        Cardiology
        Neurology

    courses:
        MBA
        MCA

    property_types:
        2BHK
        Villa

    doctors:
        Dr. Rao
        Dr. Kumar
    """

    __tablename__ = "client_structured_options"

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
    )

    # ─────────────────────────────────────────────
    # OWNERSHIP
    # ─────────────────────────────────────────────

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ─────────────────────────────────────────────
    # OPTION DATA
    # ─────────────────────────────────────────────

    source_key: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    # departments
    # courses
    # doctors
    # property_types
    # services
    # branches

    option_value: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    normalized_value: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
    )
    confidence_score: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    # Extraction confidence
    # 0.0 → 1.0

    # ─────────────────────────────────────────────
    # SOURCE TRACKING
    # ─────────────────────────────────────────────

    source_document_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    document_version: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        index=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        index=True,
    )

    # ─────────────────────────────────────────────
    # TIMESTAMPS
    # ─────────────────────────────────────────────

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
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        index=True,
    )
    # ─────────────────────────────────────────────
    # RELATIONSHIPS
    # ─────────────────────────────────────────────

    client: Mapped["Client"] = relationship(
        back_populates="structured_options",
        foreign_keys=[client_id],
    )

    document: Mapped["Document | None"] = relationship(
        back_populates="structured_options",
        foreign_keys=[source_document_id],
    )

    # ─────────────────────────────────────────────
    # CONSTRAINTS & INDEXES
    # ─────────────────────────────────────────────

    __table_args__ = (

        Index(
            "uq_client_option_active",
            "client_id",
            "source_key",
            "normalized_value",
            unique=True,
            postgresql_where=text("deleted_at IS NULL")
        ),

        CheckConstraint(
            "confidence_score IS NULL OR "
            "(confidence_score >= 0 AND confidence_score <= 1)",
            name="ck_client_option_confidence"
        ),

        Index(
            "ix_client_options_lookup",
            "client_id",
            "source_key",
            "is_active",
        ),

        Index(
            "ix_client_options_document",
            "source_document_id",
            "document_version",
        ),

        Index(
            "ix_client_options_client_active",
            "client_id",
            "is_active",
        ),
    )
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

    structured_options: Mapped[list["ClientStructuredOption"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    __table_args__ = (

        Index(
            "uq_client_file_hash_active",
            "client_id",
            "file_hash",
            unique=True,
            postgresql_where=text("deleted_at IS NULL")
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
            postgresql_where=text("deleted_at IS NULL")
        ),

        # ✅ Retrieval optimization
        Index(
            "ix_chunks_retrieval",
            "client_id",
            "embedding_id",
            postgresql_where=text("deleted_at IS NULL")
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

        Index(
        "uq_ingestion_idempotency",
        "idempotency_key",
        unique=True,
        postgresql_where=text(
        "idempotency_key IS NOT NULL"
    ),
    ),

    Index(
        "uq_active_ingestion_job",
        "document_id",
        unique=True,
        postgresql_where=text(
            "status IN ('queued','chunking','embedding','indexing')"
        )
    ),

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

    Changes from previous version:
    - REMOVED current_flow (ConversationFlow enum) → not scalable
    - ADDED   active_flow_template_id (FK)         → dynamic flow reference
    - ADDED   current_flow_name (String snapshot)  → survives template deletion
    - ConversationFlow enum deleted entirely
    """

    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=new_uuid
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    channel: Mapped[ChannelEnum] = mapped_column(
        Enum(ChannelEnum),
        default=ChannelEnum.web,
        nullable=False
    )

    external_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True
    )

    # ─────────────────────────────────────────────────────────────
    # FSM
    # ─────────────────────────────────────────────────────────────

    lead_fsm_state: Mapped[LeadFSMState] = mapped_column(
        Enum(LeadFSMState),
        default=LeadFSMState.idle,
        nullable=False
    )

    # ─────────────────────────────────────────────────────────────
    # MULTILINGUAL SUPPORT
    # ─────────────────────────────────────────────────────────────

    conversation_language: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        index=True
    )
    # Detected by FastText on first message
    # "te", "hi", "ta", "en" etc.

    # ─────────────────────────────────────────────────────────────
    # CONVERSATION FLOW TRACKING
    # ─────────────────────────────────────────────────────────────
    # ❌ REMOVED: current_flow (ConversationFlow enum)
    #    Reason: enum is hardcoded, not scalable for SaaS
    #    Every new business flow required code change + migration
    # ─────────────────────────────────────────────────────────────

    active_flow_template_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("chat_flow_templates.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    # FK → ChatFlowTemplate
    # Points to exact flow template being executed
    # NULL = no active flow, user in open QA mode
    # Gives full access to flow steps via join

    current_flow_name: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True
    )
    # Denormalized snapshot of flow_name at activation time
    # Survives even if template is later deleted/renamed
    # "property_search_flow" / "appointment_booking_flow"
    # "admission_enquiry_flow" / "visa_assistance_flow"
    # Set together with active_flow_template_id always

    conversation_mode: Mapped[str] = mapped_column(
        String(20),
        default="open",
        nullable=False
    )
    # Current mode of conversation:
    # "guided"       → user going through step by step flow
    # "open"         → user asking free questions (RAG mode)
    # "hybrid"       → started guided, now in open QA
    # "lead_capture" → currently collecting lead details

    # ─────────────────────────────────────────────────────────────
    # GUIDED FLOW PROGRESS
    # ─────────────────────────────────────────────────────────────

    current_step: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )
    # Which step user is currently on in guided flow
    # 0 = not started
    # 1 = first question shown
    # 2 = second question shown etc.

    flow_collected_data: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )
    # Answers collected so far in guided flow
    #
    # Real estate example:
    # {
    #   "intent": "buy",
    #   "property_type": "2BHK",
    #   "budget": "30-50L",
    #   "location": "Kakinada"
    # }
    # Hospital example:
    # {
    #   "department": "Cardiology",
    #   "appointment_date": "2026-06-05"
    # }
    # Education example:
    # {
    #   "course": "B.Tech",
    #   "intake": "2026"
    # }

    is_flow_complete: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False
    )
    # True when all guided flow steps are done
    # Triggers lead capture after this

    # ─────────────────────────────────────────────────────────────
    # QUICK ACTION ANALYTICS
    # ─────────────────────────────────────────────────────────────

    selected_quick_action: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )
    # Which menu button user clicked first
    # "Buy Property" / "Book Appointment" / "Get Callback"

    # ─────────────────────────────────────────────────────────────
    # BOT CONTEXT
    # ─────────────────────────────────────────────────────────────

    last_bot_action: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )
    # What bot did in last turn — helps FSM know context
    # "showed_menu" / "asked_step_1" / "asked_phone" /
    # "asked_confirmation" / "saved_lead"

    # ─────────────────────────────────────────────────────────────
    # SESSION CONTEXT
    # ─────────────────────────────────────────────────────────────

    context_data: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )
    # General purpose session context
    # Anything extra that doesn't fit above fields

    # ─────────────────────────────────────────────────────────────
    # TIMESTAMPS
    # ─────────────────────────────────────────────────────────────

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False
    )

    # ─────────────────────────────────────────────────────────────
    # RELATIONSHIPS
    # ─────────────────────────────────────────────────────────────

    client: Mapped["Client"] = relationship(
        back_populates="chat_sessions",
        passive_deletes=True
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    retrieval_traces: Mapped[list["RetrievalTrace"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    intent_decision_logs: Mapped[list["IntentDecisionLog"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    lead_flow_events: Mapped[list["LeadFlowEvent"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    flow_sessions: Mapped[list["ChatFlowSession"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    active_flow_template: Mapped["ChatFlowTemplate | None"] = relationship(
        foreign_keys=[active_flow_template_id]
    )

    # ─────────────────────────────────────────────────────────────
    # CONSTRAINTS & INDEXES
    # ─────────────────────────────────────────────────────────────

    __table_args__ = (

        UniqueConstraint(
            "client_id",
            "channel",
            "external_id",
            name="uq_chat_sessions_client_channel_external",
        ),

        CheckConstraint(
            "conversation_mode IN ('guided', 'open', 'hybrid', 'lead_capture')",
            name="ck_chat_session_conversation_mode"
        ),

        CheckConstraint(
            "current_step >= 0",
            name="ck_chat_session_current_step_non_negative"
        ),

        # Language filtering
        Index(
            "ix_chat_sessions_conversation_language",
            "conversation_language"
        ),

        # ❌ REMOVED: ix_chat_sessions_current_flow
        #    (was indexing ConversationFlow enum — now deleted)

        # Active flow template lookup
        Index(
            "ix_chat_sessions_active_flow_template",
            "active_flow_template_id"
        ),

        # Flow name lookup (for analytics + debugging)
        Index(
            "ix_chat_sessions_current_flow_name",
            "client_id",
            "current_flow_name"
        ),

        # Filter active guided sessions fast
        Index(
            "ix_chat_sessions_mode_flow",
            "client_id",
            "conversation_mode",
            "active_flow_template_id"
        ),

        # Find incomplete flows
        Index(
            "ix_chat_sessions_flow_complete",
            "client_id",
            "is_flow_complete"
        ),
    )

# ═════════════════════════════════════════════════════════════════════════════
# GUIDED FLOW — ChatFlowSession
# ═════════════════════════════════════════════════════════════════════════════

class ChatFlowSession(Base):
    """
    Tracks user's real-time progress inside a guided flow.

    One ChatSession can have multiple ChatFlowSessions
    (user can go through different flows in same conversation)

    How it works:
    1. User triggers a flow (clicks menu or intent detected)
    2. ChatFlowSession created with flow_template_id
    3. Each answer saved in collected_data step by step
    4. When all steps done → status = completed
    5. Lead capture auto triggered
    6. qualification_data copied to Lead table
    """

    __tablename__ = "chat_flow_sessions"

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True
    )

    # ─────────────────────────────────────────────────────────────
    # OWNERSHIP
    # ─────────────────────────────────────────────────────────────

    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    # Which chat session this flow belongs to

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    # Which tenant

    flow_template_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("chat_flow_templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    # Which flow template is being executed
    flow_template_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )
    lead_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    # Lead created after this flow completed
    # NULL until flow completes and lead is captured

    # ─────────────────────────────────────────────────────────────
    # FLOW PROGRESS
    # ─────────────────────────────────────────────────────────────

    current_step: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )
    # Which step user is currently on
    # 0 = not started
    # 1 = first question shown
    # 2 = second question shown etc.

    total_steps: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )
    # Copied from ChatFlowTemplate.total_steps
    # Denormalized for fast progress calculation

    collected_data: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )
    # Answers collected step by step
    #
    # Real estate — after step 2:
    # {
    #   "intent": "buy",
    #   "property_type": "2BHK"
    #   # budget and location not yet collected
    # }
    #
    # Real estate — after all steps:
    # {
    #   "intent": "buy",
    #   "property_type": "2BHK",
    #   "budget": "30-50L",
    #   "location": "Kakinada"
    # }
    #
    # Hospital — after all steps:
    # {
    #   "department": "Cardiology",
    #   "appointment_date": "2026-06-05"
    # }
    #
    # Education — after all steps:
    # {
    #   "course": "B.Tech",
    #   "intake_year": "2026"
    # }

    skipped_steps: Mapped[list[int]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Steps user skipped (optional steps)
    # [3, 4] means step 3 and 4 were skipped

    # ─────────────────────────────────────────────────────────────
    # FLOW STATUS
    # ─────────────────────────────────────────────────────────────

    status: Mapped[str] = mapped_column(
        String(20),
        default="active",
        nullable=False,
        index=True
    )
    # "active"    → user is currently in this flow
    # "completed" → all steps done, lead capture triggered
    # "abandoned" → user left flow midway
    # "paused"    → user switched to open QA temporarily

    trigger_source: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="quick_action"
    )
    # How this flow was triggered
    # "quick_action" → user clicked menu button
    # "intent"       → LLM detected intent
    # "keyword"      → keyword match triggered
    # "manual"       → admin forced flow

    # ─────────────────────────────────────────────────────────────
    # STEP HISTORY (NEW)
    # Full audit of every step interaction
    # ─────────────────────────────────────────────────────────────

    step_history: Mapped[list[dict]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Full log of every step interaction
    # [
    #   {
    #     "step": 1,
    #     "field": "intent",
    #     "question": "మీరు ఏం కావాలి?",
    #     "answer": "Buy",
    #     "answered_at": "2026-06-02T10:01:00Z",
    #     "retries": 0        ← how many times user gave wrong input
    #   },
    #   {
    #     "step": 2,
    #     "field": "property_type",
    #     "question": "Property type?",
    #     "answer": "2BHK",
    #     "answered_at": "2026-06-02T10:01:30Z",
    #     "retries": 1        ← user gave wrong input once
    #   }
    # ]

    # ─────────────────────────────────────────────────────────────
    # LANGUAGE
    # ─────────────────────────────────────────────────────────────

    detected_language: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True
    )
    # Language detected by FastText for this flow session
    # "te" / "hi" / "ta" / "en"
    # Used by multilingual helper to translate steps

    # ─────────────────────────────────────────────────────────────
    # TIMESTAMPS
    # ─────────────────────────────────────────────────────────────

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True
    )

    last_step_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    # When user last answered a step
    # Used to detect abandoned flows (timeout)

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True
    )
    # When all steps completed
    # NULL until status = completed

    abandoned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    # When flow was abandoned
    # NULL unless status = abandoned

    # ─────────────────────────────────────────────────────────────
    # RELATIONSHIPS
    # ─────────────────────────────────────────────────────────────

    session: Mapped["ChatSession"] = relationship(
        back_populates="flow_sessions",
        passive_deletes=True
    )

    flow_template: Mapped["ChatFlowTemplate"] = relationship(
        back_populates="flow_sessions",
        passive_deletes=True
    )

    client: Mapped["Client"] = relationship(
        foreign_keys=[client_id]
    )

    lead: Mapped["Lead | None"] = relationship(
        foreign_keys=[lead_id]
    )

    # ─────────────────────────────────────────────────────────────
    # CONSTRAINTS & INDEXES
    # ─────────────────────────────────────────────────────────────

    __table_args__ = (

        CheckConstraint(
            "status IN ('active', 'completed', 'abandoned', 'paused')",
            name="ck_flow_session_status"
        ),

        CheckConstraint(
            "current_step >= 0",
            name="ck_flow_session_current_step"
        ),

        CheckConstraint(
            "total_steps >= 0",
            name="ck_flow_session_total_steps"
        ),

        CheckConstraint(
            "current_step <= total_steps",
            name="ck_flow_session_step_progress"
        ),

        CheckConstraint(
            "trigger_source IN ('quick_action', 'intent', 'keyword', 'manual')",
            name="ck_flow_session_trigger_source"
        ),

        # Only ONE active flow per chat session at a time
        Index(
            "uq_one_active_flow_per_session",
            "session_id",
            unique=True,
            postgresql_where=text("status = 'active'")
        ),

        # Fast lookup — active flows per client
        Index(
            "ix_flow_session_client_status",
            "client_id",
            "status",
            "started_at"
        ),

        # Fast lookup — flows per session
        Index(
            "ix_flow_session_session_status",
            "session_id",
            "status"
        ),

        # Abandoned flow detection
        Index(
            "ix_flow_session_last_step",
            "status",
            "last_step_at"
        ),

        # Analytics — completed flows
        Index(
            "ix_flow_session_completed",
            "client_id",
            "completed_at"
        ),
    )

# ═════════════════════════════════════════════════════════════════════════════
# GUIDED FLOW — ChatFlowTemplate
# ═════════════════════════════════════════════════════════════════════════════

class ChatFlowTemplate(Base):
    """
    Step by step guided flow template per business per tenant.

    Two levels:
    - System level  → created by admin, applies to all tenants
                      of same business_category
    - Tenant level  → created by tenant, overrides system template

    How it works:
    1. Tenant onboards as real_estate
    2. System template for real_estate auto-loaded
    3. Tenant can customize their own flow on top
    4. When user chats → correct flow loaded by business_category
    5. Bot follows steps one by one
    6. Collected data saved in ChatFlowSession
    """

    __tablename__ = "chat_flow_templates"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True
    )

    # ─────────────────────────────────────────────────────────────
    # OWNERSHIP
    # Two levels: system (client_id=NULL) or tenant specific
    # ─────────────────────────────────────────────────────────────

    client_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=True,  # NULL = system level template
        index=True
    )
    # NULL  → applies to ALL tenants of same business_category
    # value → tenant specific override

    # ─────────────────────────────────────────────────────────────
    # IDENTITY
    # ─────────────────────────────────────────────────────────────

    business_category: Mapped[BusinessCategory] = mapped_column(
        Enum(BusinessCategory),
        nullable=False,
        index=True
    )
    # real_estate / hospital / education / automobile etc.

    flow_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )
    # "property_search_flow"
    # "appointment_booking_flow"
    # "admission_enquiry_flow"
    # "test_drive_flow"

    flow_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="guided"
    )
    version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False
    )

    display_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    # ─────────────────────────────────────────────────────────────
    # TRIGGER CONFIG
    # What activates this flow
    # ─────────────────────────────────────────────────────────────

    trigger_quick_actions: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Which menu button triggers this flow
    # Real estate: ["Buy Property", "Sell Property", "Rental"]
    # Hospital:    ["Book Appointment", "Find Doctor"]
    # Education:   ["Admissions", "Courses"]

    trigger_intent_types: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Which LLM detected intents trigger this flow
    # Real estate: ["property_search", "site_visit", "buying"]
    # Hospital:    ["appointment", "doctor_search", "consult"]
    # Education:   ["admission", "course_enquiry", "fees"]

    trigger_keywords: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Fallback keyword triggers
    # Real estate: ["2bhk", "3bhk", "villa", "plot", "rent"]
    # Hospital:    ["doctor", "appointment", "op", "emergency"]
    # Education:   ["admission", "btech", "mba", "fees"]

    # ─────────────────────────────────────────────────────────────
    # FLOW STEPS
    # Core of this table — step by step questions
    # ─────────────────────────────────────────────────────────────

    steps: Mapped[list[dict]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )


    total_steps: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )
    # Denormalized count of steps
    # = len(steps) — updated on save

    # ─────────────────────────────────────────────────────────────
    # MESSAGES
    # ─────────────────────────────────────────────────────────────

    greeting_message: Mapped[str] = mapped_column(
        Text,
        default="Hello! Let me help you.",
        nullable=False
    )
    # Shown when flow starts
    # "మీకు property వెతకడంలో సహాయం చేస్తాను 🏠"
    # "మీకు appointment book చేయడంలో సహాయం చేస్తాను 🏥"

    completion_message: Mapped[str] = mapped_column(
        Text,
        default="Thank you! Let me connect you with our team.",
        nullable=False
    )
    # Shown when all steps completed
    # Triggers lead capture next

    fallback_message: Mapped[str] = mapped_column(
        Text,
        default="I didn't understand. Please select from the options.",
        nullable=False
    )
    # Shown when user gives invalid input at a step

    # ─────────────────────────────────────────────────────────────
    # LEAD CAPTURE CONFIG
    # ─────────────────────────────────────────────────────────────

    auto_trigger_lead_capture: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )
    # True  → automatically start lead capture after flow completes
    # False → just collect data, don't ask for contact details

    required_lead_fields: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # Which fields to collect after flow completes
    # Real estate : ["name", "phone"]
    # Hospital    : ["name", "phone"]
    # Education   : ["name", "phone", "email"]

    # ─────────────────────────────────────────────────────────────
    # LANGUAGE
    # ─────────────────────────────────────────────────────────────

    supported_languages: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )
    # ["en", "te", "hi", "ta", "kn"]
    # Steps translated by multilingual helper at runtime

    # ─────────────────────────────────────────────────────────────
    # PRIORITY & LIFECYCLE
    # ─────────────────────────────────────────────────────────────

    priority: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False
    )
    # If multiple flows match same trigger
    # higher priority wins
    # 1 = highest, 10 = lowest

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        index=True
    )

    is_system_template: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        index=True
    )
    # True  → created by admin, shared across tenants
    # False → created by specific tenant
    # ─────────────────────────────────────────────────────────────
    # UI RECOMMENDATION
    # ─────────────────────────────────────────────────────────────

    is_recommended: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        index=True,
    )
    business_template_id = mapped_column(
        Integer,
        ForeignKey(
            "business_templates.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    # ─────────────────────────────────────────────────────────────
    # RELATIONSHIPS
    # ─────────────────────────────────────────────────────────────

    client: Mapped["Client | None"] = relationship(
        foreign_keys=[client_id]
    )

    flow_sessions: Mapped[list["ChatFlowSession"]] = relationship(
        back_populates="flow_template",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    business_template = relationship(
        "BusinessTemplate",
        back_populates="flows",
    )

    # ─────────────────────────────────────────────────────────────
    # CONSTRAINTS & INDEXES
    # ─────────────────────────────────────────────────────────────

    __table_args__ = (

        CheckConstraint(
            "flow_type IN ('guided', 'hybrid', 'open')",
            name="ck_chat_flow_template_flow_type"
        ),

        CheckConstraint(
            "total_steps >= 0",
            name="ck_chat_flow_template_total_steps"
        ),

        CheckConstraint(
            "priority >= 1 AND priority <= 10",
            name="ck_chat_flow_template_priority"
        ),
        CheckConstraint(
            "version >= 1",
            name="ck_chat_flow_template_version"
        ),

        # Prevent duplicate flow names within same scope
        # Unique system flow per category
        Index(
            "uq_system_flow_template",
            "business_category",
            "flow_name",
            unique=True,
            postgresql_where=text(
                "client_id IS NULL "
                "AND deleted_at IS NULL"
            )
        ),

        # Unique tenant flow name per tenant
        Index(
            "uq_tenant_flow_template",
            "client_id",
            "flow_name",
            unique=True,
            postgresql_where=text(
                "client_id IS NOT NULL "
                "AND deleted_at IS NULL"
            )
        ),

        # Fast lookup by tenant + category
        Index(
            "ix_flow_template_client_category",
            "client_id",
            "business_category",
            "is_active",
            "deleted_at",
        ),

        # Fast trigger matching
        Index(
            "ix_flow_template_category_active",
            "business_category",
            "is_active",
            "deleted_at",
            "priority",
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

        UniqueConstraint(
            "session_id",
            "idempotency_key",
            name="uq_session_message_idempotency"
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

    Fields added:
    - flow_type          → which guided flow triggered this lead
    - qualification_data → structured answers from guided flow
    - business_category  → which business type captured this lead
    - intent_type        → what user wanted (callback/pricing/demo)
    - conversation_mode  → how lead was captured (guided/open/hybrid)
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

    # ─────────────────────────────────────────────────────────────
    # CORE DATA
    # ─────────────────────────────────────────────────────────────

    name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    phone: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True
    )

    email: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    requirement: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    custom_fields: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )
    # Flexible per business type
    # anything that doesn't fit above fields goes here

    # ─────────────────────────────────────────────────────────────
    # GUIDED FLOW DATA (NEW)
    # ─────────────────────────────────────────────────────────────

    flow_type: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True
    )
    # Which guided flow triggered this lead
    # "property_search" / "appointment" / "admissions"
    # "site_visit" / "doctor_search" / "fees" / "general"

    qualification_data: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )
    # Structured answers collected from guided flow steps
    #
    # Real estate example:
    # {
    #   "intent": "buy",
    #   "property_type": "2BHK",
    #   "budget": "30-50L",
    #   "location": "Kakinada"
    # }
    #
    # Hospital example:
    # {
    #   "department": "Cardiology",
    #   "appointment_date": "2026-06-05",
    #   "doctor_preference": "Dr. Ramesh"
    # }
    #
    # Education example:
    # {
    #   "course": "B.Tech",
    #   "intake": "2026",
    #   "qualification": "Inter"
    # }

    # ─────────────────────────────────────────────────────────────
    # BUSINESS CONTEXT (NEW)
    # ─────────────────────────────────────────────────────────────

    business_category: Mapped[BusinessCategory | None] = mapped_column(
        Enum(BusinessCategory),
        nullable=True,
        index=True
    )
    # Which business type captured this lead
    # real_estate / hospital / education / automobile etc.
    # Denormalized from Client for fast CRM filtering

    intent_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        index=True
    )
    # What user wanted when lead was captured
    # "callback" / "pricing" / "demo" /
    # "appointment" / "site_visit" / "admission"

    conversation_mode: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True
    )
    # How lead was captured
    # "guided"  → completed step by step flow
    # "open"    → asked freely, intent detected
    # "hybrid"  → mix of both

    # ─────────────────────────────────────────────────────────────
    # SOURCE TRACKING
    # ─────────────────────────────────────────────────────────────

    source: Mapped[ChannelEnum] = mapped_column(
        Enum(ChannelEnum),
        default=ChannelEnum.web,
        nullable=False
    )
    # web / whatsapp / telegram

    # ─────────────────────────────────────────────────────────────
    # CRM STATUS
    # ─────────────────────────────────────────────────────────────

    status: Mapped[LeadStatus] = mapped_column(
        Enum(LeadStatus),
        default=LeadStatus.new,
        nullable=False,
        index=True
    )

    is_repeat: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False
    )
    # True if same phone captured lead before

    last_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )
    # Last message user sent before lead was captured

    # ─────────────────────────────────────────────────────────────
    # AI LEAD INTELLIGENCE
    # ─────────────────────────────────────────────────────────────

    lead_type: Mapped[LeadType | None] = mapped_column(
        Enum(LeadType),
        nullable=True,
        index=True
    )
    # hot / warm / cold
    # classified by LLM intent classifier

    lead_score: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        index=True
    )
    # 0 to 100
    # higher = more likely to convert

    # ─────────────────────────────────────────────────────────────
    # CRM ASSIGNMENT
    # ─────────────────────────────────────────────────────────────

    assigned_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # ─────────────────────────────────────────────────────────────
    # LANGUAGE
    # ─────────────────────────────────────────────────────────────

    preferred_language: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        index=True
    )
    # Language user spoke in — detected by FastText
    # "te" / "hi" / "ta" / "en" etc.

    # ─────────────────────────────────────────────────────────────
    # TIMESTAMPS
    # ─────────────────────────────────────────────────────────────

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

    # ─────────────────────────────────────────────────────────────
    # NOTES
    # ─────────────────────────────────────────────────────────────

    notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    # ─────────────────────────────────────────────────────────────
    # RELATIONSHIPS
    # ─────────────────────────────────────────────────────────────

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

    session: Mapped["ChatSession | None"] = relationship(
        foreign_keys=[session_id]
    )

    assigned_user: Mapped["User | None"] = relationship(
        foreign_keys=[assigned_user_id]
    )

    # ─────────────────────────────────────────────────────────────
    # CONSTRAINTS & INDEXES
    # ─────────────────────────────────────────────────────────────

    __table_args__ = (

        UniqueConstraint(
            "client_id",
            "phone",
            name="uq_leads_client_phone"
        ),

        CheckConstraint(
            "lead_score IS NULL OR (lead_score >= 0 AND lead_score <= 100)",
            name="ck_lead_score_range"
        ),

        CheckConstraint(
            "conversation_mode IS NULL OR conversation_mode IN ('guided', 'open', 'hybrid')",
            name="ck_lead_conversation_mode"
        ),

        # EXISTING INDEXES
        Index("ix_leads_phone", "phone"),
        Index("ix_leads_status", "status"),
        Index("ix_leads_lead_type", "lead_type"),
        Index("ix_leads_lead_score", "lead_score"),

        # NEW INDEXES
        Index("ix_leads_flow_type", "flow_type"),
        Index("ix_leads_intent_type", "intent_type"),
        Index("ix_leads_business_category", "business_category"),

        # 🔥 CRM dashboard fast filter
        Index(
            "ix_leads_client_category_status",
            "client_id",
            "business_category",
            "status"
        ),

        # 🔥 Hot leads fast lookup
        Index(
            "ix_leads_client_type_score",
            "client_id",
            "lead_type",
            "lead_score"
        ),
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
        BigInteger, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=True, index=True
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
        String(36),
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True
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
    session: Mapped["ChatSession | None"] = relationship(
        foreign_keys=[session_id]
    )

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

    Safe for UPSERT:
    INSERT ... ON CONFLICT (client_id, date)
    DO UPDATE SET ...

    NOTE:
    When using raw SQL upserts,
    updated_at must be set manually because
    SQLAlchemy onupdate won't fire.
    """

    __tablename__ = "analytics"

    # ─────────────────────────────────────────────
    # IDENTITY
    # ─────────────────────────────────────────────

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    date: Mapped[date] = mapped_column(
        Date,
        nullable=False
    )

    # ─────────────────────────────────────────────
    # CHAT METRICS
    # ─────────────────────────────────────────────

    total_chats: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    total_tokens: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    avg_retrieval_ms: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        nullable=False
    )

    # Example:
    # {
    #   "pricing": 25,
    #   "admission": 12,
    #   "appointment": 8
    # }

    intent_breakdowns: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False
    )

    # ─────────────────────────────────────────────
    # LEAD METRICS
    # ─────────────────────────────────────────────

    leads_captured: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    # ─────────────────────────────────────────────
    # GUIDED FLOW METRICS
    # ─────────────────────────────────────────────

    flows_started: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    flows_completed: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    flows_abandoned: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    # %
    # (completed leads / completed flows) * 100

    flow_conversion_rate: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        nullable=False
    )

    # Average time taken to complete flow

    avg_flow_completion_seconds: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    # ─────────────────────────────────────────────
    # TIMESTAMPS
    # ─────────────────────────────────────────────

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False
    )
    client: Mapped["Client"] = relationship(
        back_populates="analytics",
        passive_deletes=True
    )
    # ─────────────────────────────────────────────
    # CONSTRAINTS
    # ─────────────────────────────────────────────

    __table_args__ = (

        UniqueConstraint(
            "client_id",
            "date",
            name="uq_analytics_client_date"
        ),

        CheckConstraint(
            "total_chats >= 0",
            name="ck_analytics_total_chats_non_negative"
        ),

        CheckConstraint(
            "leads_captured >= 0",
            name="ck_analytics_leads_non_negative"
        ),

        CheckConstraint(
            "total_tokens >= 0",
            name="ck_analytics_tokens_non_negative"
        ),

        CheckConstraint(
            "avg_retrieval_ms >= 0",
            name="ck_analytics_retrieval_non_negative"
        ),

        CheckConstraint(
            "flows_started >= 0",
            name="ck_analytics_flows_started_non_negative"
        ),

        CheckConstraint(
            "flows_completed >= 0",
            name="ck_analytics_flows_completed_non_negative"
        ),

        CheckConstraint(
            "flows_abandoned >= 0",
            name="ck_analytics_flows_abandoned_non_negative"
        ),

        CheckConstraint(
            "flow_conversion_rate >= 0",
            name="ck_analytics_flow_conversion_non_negative"
        ),

        CheckConstraint(
            "avg_flow_completion_seconds >= 0",
            name="ck_analytics_avg_flow_completion_non_negative"
        ),

        CheckConstraint(
            "flow_conversion_rate <= 100",
            name="ck_analytics_flow_conversion_max"
        ),
    )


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
        Index(
            "ix_rate_limit_lookup",
            "client_id",
            "ip_address",
            "window_start"
        ),

        CheckConstraint(
            "request_count >= 0",
            name="ck_rate_limit_non_negative"
        ),
    )


class WhatsAppIntegration(Base):
    __tablename__ = "whatsapp_integrations"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    phone_number_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True
    )

    whatsapp_business_account_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    business_phone_number: Mapped[str] = mapped_column(
        String(30),
        nullable=False
    )

    encrypted_access_token: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    # 🔥 NEW
    last_token_refresh_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    webhook_verify_token: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    webhook_status: Mapped[str] = mapped_column(
        String(50),
        default="pending",
        nullable=False
    )

    # 🔥 NEW
    last_webhook_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    business_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    display_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    owner_phone_number: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
        index=True
    )

    notification_numbers: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False
    )

    # 🔥 NEW
    last_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False
    )

    client: Mapped["Client"] = relationship(
        back_populates="whatsapp_integrations"
    )

    __table_args__ = (

        UniqueConstraint(
            "client_id",
            "business_phone_number",
            name="uq_client_whatsapp_number"
        ),

        UniqueConstraint(
            "client_id",
            "whatsapp_business_account_id",
            name="uq_client_waba"
        ),

        Index(
            "ix_whatsapp_phone_number_id",
            "phone_number_id"
        ),

        Index(
            "ix_whatsapp_owner_phone",
            "owner_phone_number"
        ),

        Index(
            "ix_whatsapp_webhook_status",
            "webhook_status"
        ),

        CheckConstraint(
            "webhook_status IN ('pending', 'verified', 'failed', 'disabled')",
            name="ck_whatsapp_webhook_status"
        ),
    )
class TelegramIntegration(Base):
    __tablename__ = "telegram_integrations"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True
    )

    client_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    encrypted_bot_token: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    bot_username: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    # 🔥 NEW: Telegram bot id
    bot_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True
    )

    # 🔥 Owner/Admin Telegram Chat ID
    owner_chat_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True
    )

    # 🔥 Health Monitoring
    last_webhook_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    # 🔥 Error Tracking
    last_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False
    )

    client: Mapped["Client"] = relationship(
        back_populates="telegram_integrations"
    )

    __table_args__ = (

        UniqueConstraint(
            "client_id",
            "bot_username",
            name="uq_client_telegram_bot"
        ),

        Index(
            "ix_telegram_bot_token",
            "encrypted_bot_token"
        ),

        Index(
            "ix_telegram_owner_chat_id",
            "owner_chat_id"
        ),

        Index(
            "ix_telegram_bot_id",
            "bot_id"
        ),

        Index(
            "ix_telegram_active",
            "is_active"
        ),
    )