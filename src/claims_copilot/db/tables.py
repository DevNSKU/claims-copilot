"""Database tables. Rules that must never break are constraints here, not only checks in Python."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    LargeBinary,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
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
        CheckConstraint("role IN ('admin','adjuster','viewer')", name="role_valid"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    username: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApiKeyRow(Base):
    __tablename__ = "api_keys"
    __table_args__ = (UniqueConstraint("key_hash"),)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    key_hash: Mapped[str] = mapped_column(CHAR(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PolicyFormRow(Base):
    __tablename__ = "policy_forms"
    __table_args__ = (UniqueConstraint("code"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    licence: Mapped[str] = mapped_column(Text)


class PolicyRow(Base):
    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("policy_number"),
        CheckConstraint("coverage_limit > 0", name="coverage_limit_positive"),
        CheckConstraint("deductible >= 0", name="deductible_not_negative"),
        CheckConstraint("currency IN ('USD')", name="currency_valid"),
        CheckConstraint("end_date > start_date", name="ends_after_start"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    policy_number: Mapped[str] = mapped_column(Text)
    form_id: Mapped[UUID] = mapped_column(ForeignKey("policy_forms.id"))
    insured_name: Mapped[str] = mapped_column(Text)
    mortgagee_name: Mapped[str | None] = mapped_column(Text)
    coverage_limit: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    deductible: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(CHAR(3))
    start_date: Mapped[date]
    end_date: Mapped[date]


class PolicyClauseRow(Base):
    __tablename__ = "policy_clauses"
    __table_args__ = (
        UniqueConstraint("form_id", "section_id"),
        CheckConstraint(
            "kind IN ('coverage','exclusion','condition','definition','deductible','limit')",
            name="kind_valid",
        ),
        Index("ix_policy_clauses_search_text", "search_text", postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    form_id: Mapped[UUID] = mapped_column(ForeignKey("policy_forms.id"))
    section_id: Mapped[str] = mapped_column(Text)
    heading: Mapped[str] = mapped_column(Text)
    heading_path: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    ordinal: Mapped[int]
    search_text: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', heading || ' ' || text)", persisted=True),
        deferred=True,
    )
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR(384), deferred=True)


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
        CheckConstraint(
            "status IN ('RECEIVED','NEEDS_INFO') OR num_nulls(policy_number, claimant_name, "
            "loss_date, reported_amount, description) = 0",
            name="details_known",
        ),
        Index("ix_claims_created_at_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    claim_number: Mapped[str] = mapped_column(
        Text, server_default=text("'CLM-' || nextval('claim_number_seq')")
    )
    status: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(server_default=text("1"))
    policy_number: Mapped[str | None] = mapped_column(Text)
    claimant_name: Mapped[str | None] = mapped_column(Text)
    loss_date: Mapped[date | None]
    reported_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(CHAR(3), server_default=text("'USD'"))
    description: Mapped[str | None] = mapped_column(Text)
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    payees: Mapped[list["PayeeRow"]] = relationship(
        order_by="PayeeRow.position", cascade="all, delete-orphan"
    )
    documents: Mapped[list["ClaimDocumentRow"]] = relationship(
        order_by="ClaimDocumentRow.created_at"
    )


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
    role: Mapped[str | None] = mapped_column(Text)
    share_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))


class ClaimDocumentRow(Base):
    """The uploaded file. Its content and text load only when they are asked for."""

    __tablename__ = "claim_documents"
    __table_args__ = (
        CheckConstraint("kind IN ('pdf','text')", name="kind_valid"),
        CheckConstraint("size_bytes BETWEEN 1 AND 5242880", name="size_range"),
        Index("ix_claim_documents_claim_id", "claim_id"),
        Index("ix_claim_documents_sha256", "sha256"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    claim_id: Mapped[UUID] = mapped_column(ForeignKey("claims.id"))
    kind: Mapped[str] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(CHAR(64))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    plain_text: Mapped[str] = mapped_column(Text, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssessmentRow(Base):
    __tablename__ = "assessments"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','succeeded','failed')", name="status_valid"),
        CheckConstraint("step IN ('reading','checking_policy','proposing')", name="step_valid"),
        Index("ix_assessments_claim_id", "claim_id"),
        Index(
            "one_active_assessment",
            "claim_id",
            unique=True,
            postgresql_where=text("status IN ('queued','running')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    claim_id: Mapped[UUID] = mapped_column(ForeignKey("claims.id"))
    status: Mapped[str] = mapped_column(Text)
    step: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProposalRow(Base):
    """What was suggested. A row is never changed; a new assessment adds a new version."""

    __tablename__ = "proposals"
    __table_args__ = (
        UniqueConstraint("claim_id", "version"),
        CheckConstraint("outcome IN ('APPROVE','REJECT','NEEDS_INFO')", name="outcome_valid"),
        CheckConstraint(
            "payable >= 0 AND payable <= coverage_limit AND payable <= covered_loss",
            name="payable_range",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    claim_id: Mapped[UUID] = mapped_column(ForeignKey("claims.id"))
    version: Mapped[int]
    outcome: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    covered_loss: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    coverage_limit: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    deductible: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    payable: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(CHAR(3))
    split: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LLMCallRow(Base):
    __tablename__ = "llm_calls"
    __table_args__ = (
        CheckConstraint("status IN ('ok','error')", name="status_valid"),
        Index("ix_llm_calls_claim_id", "claim_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    claim_id: Mapped[UUID] = mapped_column(ForeignKey("claims.id"))
    purpose: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    latency_ms: Mapped[int]
    status: Mapped[str] = mapped_column(Text)
    prompt: Mapped[str] = mapped_column(Text)
    answer: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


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
    proposal_id: Mapped[UUID | None] = mapped_column(ForeignKey("proposals.id"))
    split_changed: Mapped[bool] = mapped_column(server_default=false())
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
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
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
