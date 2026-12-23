"""Database tables. Rules that must never break are constraints here, not only checks in Python."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    func,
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


class ClaimRow(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RECEIVED','EXTRACTED','NEEDS_INFO','PROPOSED','PAID','REJECTED')",
            name="status_valid",
        ),
        CheckConstraint("reported_amount > 0", name="reported_amount_positive"),
        Index("ix_claims_created_at_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(Text)
    policy_number: Mapped[str] = mapped_column(Text)
    claimant_name: Mapped[str] = mapped_column(Text)
    loss_date: Mapped[date]
    reported_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    description: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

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


class AuditEventRow(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("actor_kind IN ('user','system','ai')", name="actor_kind_valid"),
        Index("ix_audit_events_claim_id_id", "claim_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    claim_id: Mapped[UUID | None] = mapped_column(ForeignKey("claims.id"))
    actor_kind: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
