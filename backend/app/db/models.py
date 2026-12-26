# backend/app/db/models.py
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Shipment(Base):
    """Cached NDR shipment record synchronized from Dellivery TMS."""
    __tablename__ = "shipments"

    awb: Mapped[str] = mapped_column(String(64), primary_key=True)
    ndr_id: Mapped[str | None] = mapped_column(String(64), index=True)
    brand: Mapped[str] = mapped_column(String(128), index=True, default="Unknown")
    reason_code: Mapped[str] = mapped_column(String(64), index=True)
    courier_remark: Mapped[str | None] = mapped_column(Text)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    attempted_at: Mapped[str | None] = mapped_column(String(64))

    payment_mode: Mapped[str] = mapped_column(String(32), default="COD")
    cod_amount: Mapped[float] = mapped_column(Float, default=0.0)

    # Local PII (NEVER sent raw to external LLM APIs or application logs)
    customer_name: Mapped[str] = mapped_column(String(128), default="Customer")
    customer_phone: Mapped[str] = mapped_column(String(32), default="")
    preferred_language: Mapped[str | None] = mapped_column(String(32))

    address_line1: Mapped[str] = mapped_column(Text, default="")
    address_landmark: Mapped[str | None] = mapped_column(Text)
    address_city: Mapped[str] = mapped_column(String(128), default="")
    address_pincode: Mapped[str] = mapped_column(String(16), default="")

    items_json: Mapped[list] = mapped_column(JSON, default=list)
    raw_tms_json: Mapped[dict] = mapped_column(JSON, default=dict)

    # Resolution tracking
    status: Mapped[str] = mapped_column(String(32), index=True, default="open")
    # open | contacted | resolved | rto | opted_out | escalated
    outcome_action: Mapped[str | None] = mapped_column(String(32), index=True)
    # reattempt | address_update | prepaid | rto | opt_out | escalated | closed_abuse
    outcome_payload: Mapped[dict | None] = mapped_column(JSON)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="shipment", cascade="all, delete-orphan"
    )
    timeline_events: Mapped[list["TimelineEvent"]] = relationship(
        back_populates="shipment", cascade="all, delete-orphan"
    )


class Conversation(Base):
    """One rescue chat session for a shipment NDR."""
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    awb: Mapped[str] = mapped_column(ForeignKey("shipments.awb"), index=True)
    # Per-conversation TMS key (required so eval hooks work with grader tenant keys)
    tms_api_key: Mapped[str] = mapped_column(String(128), default="")

    language: Mapped[str] = mapped_column(String(32), default="en")
    # FSM states:
    # AWAITING_REPLY | CONFIRMING | RESOLVED | RTO | OPTED_OUT | CLOSED_ABUSE | HUMAN_HANDOFF
    state: Mapped[str] = mapped_column(String(32), index=True, default="AWAITING_REPLY")
    human_takeover: Mapped[bool] = mapped_column(Boolean, default=False)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    reminder_sent: Mapped[bool] = mapped_column(Boolean, default=False)

    # Pending structured action awaiting customer's "Yes, correct" confirmation
    pending_action: Mapped[str | None] = mapped_column(String(32))
    pending_payload: Mapped[dict | None] = mapped_column(JSON)

    # Cost & telemetry for ₹/rescued shipment KPI
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_inr: Mapped[float] = mapped_column(Float, default=0.0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    shipment: Mapped["Shipment"] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.created_at",
    )


class Message(Base):
    """Individual chat turn (customer, agent, ops_human, or system)."""
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id"), index=True
    )
    sender: Mapped[str] = mapped_column(String(16))  # customer | agent | human | system
    text: Mapped[str] = mapped_column(Text)
    masked_text: Mapped[str] = mapped_column(Text, default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")


class TimelineEvent(Base):
    """M4: Granular per-shipment audit trail of every event."""
    __tablename__ = "timeline_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    awb: Mapped[str] = mapped_column(ForeignKey("shipments.awb"), index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    # Examples: ndr_ingested, outreach_sent, customer_replied, pincode_checked,
    # confirmation_requested, tms_write_attempted, tms_write_succeeded,
    # tms_write_reconciled, reminder_sent, human_takeover, opt_out, rto_confirmed
    actor: Mapped[str] = mapped_column(String(32), default="agent")
    summary: Mapped[str] = mapped_column(Text)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)  # Always PII-masked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    shipment: Mapped["Shipment"] = relationship(back_populates="timeline_events")


class WriteOutbox(Base):
    """M2/M4: Guarantees exactly-once TMS write-backs even on dropped HTTP responses."""
    __tablename__ = "write_outbox"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_write_outbox_idempotency_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    awb: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(32))  # reattempt | address | payment-mode | rto | opt-out
    idempotency_key: Mapped[str] = mapped_column(String(128), index=True)
    endpoint: Mapped[str] = mapped_column(String(256))
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)

    status: Mapped[str] = mapped_column(String(32), default="pending")
    # pending | succeeded | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_http_status: Mapped[int | None] = mapped_column(Integer)
    response_json: Mapped[dict | None] = mapped_column(JSON)
    last_error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class User(Base):
    """Application user account with role-based access privileges."""
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(32), index=True, default="customer")
    # admin | ops_agent | brand_viewer | customer
    brand_scope: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class UserSession(Base):
    """Persistent opaque bearer token session stored hashed in PostgreSQL/SQLite."""
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    user_agent: Mapped[str | None] = mapped_column(String(256), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped["User"] = relationship(back_populates="sessions")


class AuthAuditLog(Base):
    """Security & privileged-action audit log for administrators."""
    __tablename__ = "auth_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    actor_email: Mapped[str] = mapped_column(String(255), index=True, default="anonymous")
    actor_role: Mapped[str] = mapped_column(String(32), default="anonymous")
    action: Mapped[str] = mapped_column(String(64), index=True)
    target: Mapped[str | None] = mapped_column(String(128), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)