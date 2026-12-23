"""Database tables. Rules that must never break are constraints here, not only checks in Python."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class UserRow(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username"),
        CheckConstraint("role IN ('adjuster','viewer')", name="role_valid"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    username: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClaimRow(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RECEIVED','EXTRACTED','NEEDS_INFO','PROPOSED','PAID','REJECTED')",
            name="status_valid",
        ),
        CheckConstraint("reported_amount > 0", name="reported_amount_positive"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("currency IN ('USD')", name="currency_valid"),
        UniqueConstraint("claim_number"),
        Index("ix_claims_created_at_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    claim_number: Mapped[str] = mapped_column(
        Text, server_default=text("'CLM-' || nextval('claim_number_seq')")
    )
    status: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(server_default=text("1"))
    policy_number: Mapped[str] = mapped_column(Text)
    claimant_name: Mapped[str] = mapped_column(Text)
    loss_date: Mapped[date]
    reported_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(CHAR(3), server_default=text("'USD'"))
    description: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    payees: Mapped[list["PayeeRow"]] = relationship(order_by="PayeeRow.position")


class PayeeRow(Base):
    __tablename__ = "payees"
    __table_args__ = (
        UniqueConstraint("claim_id", "position"),
        CheckConstraint("role IN ('insured','mortgagee','contractor','other')", name="role_valid"),
        CheckConstraint("share_percent > 0 AND share_percent <= 100", name="share_percent_range"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    claim_id: Mapped[UUID] = mapped_column(ForeignKey("claims.id"))
    position: Mapped[int]
    name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    share_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))


class DecisionRow(Base):
    __tablename__ = "decisions"
    __table_args__ = (
        UniqueConstraint("id", "action"),
        CheckConstraint("action IN ('approve','reject','request_info')", name="action_valid"),
        CheckConstraint(
            "action = 'approve' OR (reason IS NOT NULL AND btrim(reason) <> '')",
            name="reason_required",
        ),
        CheckConstraint("(action = 'approve') = (split IS NOT NULL)", name="split_only_on_approve"),
        Index("ix_decisions_claim_id", "claim_id"),
        Index(
            "one_final_decision",
            "claim_id",
            unique=True,
            postgresql_where=text("action IN ('approve','reject')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    claim_id: Mapped[UUID] = mapped_column(ForeignKey("claims.id"))
    action: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    split: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    decided_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PaymentRow(Base):
    __tablename__ = "payments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["decision_id", "decision_action"], ["decisions.id", "decisions.action"]
        ),
        UniqueConstraint("decision_id", "payee_id"),
        CheckConstraint("decision_action = 'approve'", name="approved_only"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("status IN ('created')", name="status_valid"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    decision_id: Mapped[UUID]
    decision_action: Mapped[str] = mapped_column(Text)
    payee_id: Mapped[UUID] = mapped_column(ForeignKey("payees.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(CHAR(3))
    status: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IdempotencyKeyRow(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (CheckConstraint("length(key) BETWEEN 1 AND 200", name="key_length"),)

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    request_hash: Mapped[str] = mapped_column(CHAR(64))
    response_body: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditEventRow(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("actor_kind IN ('user','system','ai')", name="actor_kind_valid"),
        Index("ix_audit_events_claim_id_id", "claim_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    claim_id: Mapped[UUID | None] = mapped_column(ForeignKey("claims.id"))
    actor_kind: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(Text)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
