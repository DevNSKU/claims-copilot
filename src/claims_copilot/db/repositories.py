"""Claim storage: PostgreSQL for the app, in memory for fast API tests."""

from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from claims_copilot.db.tables import ClaimRow, PayeeRow
from claims_copilot.domain.models import Claim, ClaimStatus, Payee, PayeeRole


class ClaimRepository(Protocol):
    def add(self, claim: Claim) -> Claim: ...

    def get(self, claim_id: UUID) -> Claim | None: ...

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]: ...


class InMemoryClaimRepository:
    def __init__(self) -> None:
        self._claims: dict[UUID, Claim] = {}

    def add(self, claim: Claim) -> Claim:
        self._claims[claim.id] = claim
        return claim

    def get(self, claim_id: UUID) -> Claim | None:
        return self._claims.get(claim_id)

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]:
        in_order = enumerate(self._claims.values())
        newest_first = [
            claim
            for _, claim in sorted(in_order, key=lambda p: (p[1].created_at, p[0]), reverse=True)
        ]
        return newest_first[offset : offset + limit], len(newest_first)


def to_row(claim: Claim) -> ClaimRow:
    return ClaimRow(
        id=claim.id,
        status=claim.status.value,
        policy_number=claim.policy_number,
        claimant_name=claim.claimant_name,
        loss_date=claim.loss_date,
        reported_amount=claim.reported_amount,
        description=claim.description,
        created_at=claim.created_at,
        payees=[
            PayeeRow(
                position=position,
                name=payee.name,
                role=payee.role.value,
                share_percent=payee.share_percent,
            )
            for position, payee in enumerate(claim.payees)
        ],
    )


def to_claim(row: ClaimRow) -> Claim:
    return Claim(
        id=row.id,
        status=ClaimStatus(row.status),
        policy_number=row.policy_number,
        claimant_name=row.claimant_name,
        loss_date=row.loss_date,
        reported_amount=row.reported_amount,
        description=row.description,
        created_at=row.created_at,
        payees=[
            Payee(name=payee.name, role=PayeeRole(payee.role), share_percent=payee.share_percent)
            for payee in row.payees
        ],
    )


class PostgresClaimRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def add(self, claim: Claim) -> Claim:
        with self._sessions.begin() as session:
            session.add(to_row(claim))
        return claim

    def get(self, claim_id: UUID) -> Claim | None:
        with self._sessions() as session:
            row = session.get(ClaimRow, claim_id)
            return to_claim(row) if row else None

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]:
        page = (
            select(ClaimRow)
            .options(selectinload(ClaimRow.payees))
            .order_by(ClaimRow.created_at.desc(), ClaimRow.id.desc())
            .limit(limit)
            .offset(offset)
        )
        with self._sessions() as session:
            total = session.scalar(select(func.count()).select_from(ClaimRow)) or 0
            return [to_claim(row) for row in session.scalars(page)], total
