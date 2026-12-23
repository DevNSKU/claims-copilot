"""Add synthetic demo claims, one for each status. Safe to run again: existing claims are kept."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from claims_copilot.config import Settings
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_engine
from claims_copilot.db.tables import UserRow
from claims_copilot.domain.models import (
    ActorKind,
    Claim,
    ClaimStatus,
    DecisionAction,
    DecisionRequest,
    Payee,
    PayeeRole,
    UserRole,
)

SEED_LOCK = 20261223
DEMO_ADJUSTER = "alex.demo"


@dataclass(frozen=True)
class DemoClaim:
    claim: Claim
    steps: tuple[ClaimStatus, ...] = ()
    decision: DecisionRequest | None = None


def demo_id(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


def payee(name: str, role: PayeeRole, share: str) -> Payee:
    return Payee(name=name, role=role, share_percent=Decimal(share))


def demo_claims() -> list[DemoClaim]:
    ready_for_adjuster = (ClaimStatus.EXTRACTED, ClaimStatus.PROPOSED)
    return [
        DemoClaim(
            Claim(
                id=demo_id(1),
                policy_number="POL-10000001",
                claimant_name="Sam Okafor",
                loss_date=date(2026, 11, 3),
                reported_amount=Decimal("8000.00"),
                description="Hail broke roof tiles and rain came into the attic.",
                payees=[
                    payee("Sam Okafor", PayeeRole.INSURED, "75"),
                    payee("Example Roofing", PayeeRole.CONTRACTOR, "25"),
                ],
            ),
            steps=ready_for_adjuster,
            decision=DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("7000.00")),
        ),
        DemoClaim(
            Claim(
                id=demo_id(2),
                policy_number="POL-10000002",
                claimant_name="Priya Nair",
                loss_date=date(2026, 11, 10),
                reported_amount=Decimal("3200.00"),
                description="Garage wall damaged by a slow leak that went on for about two years.",
                payees=[payee("Priya Nair", PayeeRole.INSURED, "100")],
            ),
            steps=ready_for_adjuster,
            decision=DecisionRequest(
                action=DecisionAction.REJECT,
                reason="The policy covers sudden damage, not a leak that went on for years.",
            ),
        ),
        DemoClaim(
            Claim(
                id=demo_id(3),
                policy_number="POL-10000003",
                claimant_name="Chris Meyer",
                loss_date=date(2026, 11, 18),
                reported_amount=Decimal("5400.00"),
                description="Laptop, camera and jewellery stolen from the house.",
                payees=[payee("Chris Meyer", PayeeRole.INSURED, "100")],
            ),
            steps=ready_for_adjuster,
            decision=DecisionRequest(
                action=DecisionAction.REQUEST_INFO,
                reason="Please send the police report and receipts for the stolen items.",
            ),
        ),
        DemoClaim(
            Claim(
                id=demo_id(4),
                policy_number="POL-10000004",
                claimant_name="Dana Lopez",
                loss_date=date(2026, 12, 5),
                reported_amount=Decimal("2750.00"),
                description="Small kitchen fire. Cabinets and one wall have smoke damage.",
                payees=[payee("Dana Lopez", PayeeRole.INSURED, "100")],
            ),
        ),
        DemoClaim(
            Claim(
                id=demo_id(5),
                policy_number="POL-10000005",
                claimant_name="Lee Chen",
                loss_date=date(2026, 12, 8),
                reported_amount=Decimal("1980.00"),
                description="A tree branch fell in a storm and broke the front window.",
                payees=[payee("Lee Chen", PayeeRole.INSURED, "100")],
            ),
            steps=(ClaimStatus.EXTRACTED,),
        ),
        DemoClaim(
            Claim(
                id=demo_id(6),
                policy_number="POL-10000006",
                claimant_name="Jordan Rivera",
                loss_date=date(2026, 12, 1),
                reported_amount=Decimal("12500.00"),
                description="A pipe burst and water damaged the kitchen floor.",
                payees=[
                    payee("Jordan Rivera", PayeeRole.INSURED, "66.67"),
                    payee("Example Bank", PayeeRole.MORTGAGEE, "33.33"),
                ],
            ),
            steps=ready_for_adjuster,
        ),
    ]


def demo_adjuster(sessions: sessionmaker[Session]) -> UUID:
    with sessions.begin() as session:
        user = session.scalar(select(UserRow).where(UserRow.username == DEMO_ADJUSTER))
        if user is None:
            user = UserRow(
                username=DEMO_ADJUSTER, display_name="Alex Demo", role=UserRole.ADJUSTER.value
            )
            session.add(user)
            session.flush()
        return user.id


def seed(engine: Engine) -> int:
    """Add the missing demo claims in one transaction and return how many were added."""
    added = 0
    with engine.begin() as connection:
        connection.execute(select(func.pg_advisory_xact_lock(SEED_LOCK)))
        sessions = sessionmaker(connection, join_transaction_mode="create_savepoint")
        repository = PostgresClaimRepository(sessions)
        adjuster_id = demo_adjuster(sessions)
        for demo in demo_claims():
            claim_id = demo.claim.id
            if repository.get(claim_id) is not None:
                continue
            repository.add(demo.claim)
            for status in demo.steps:
                repository.change_status(claim_id, status, ActorKind.SYSTEM)
            if demo.decision is not None:
                repository.decide(claim_id, demo.decision, adjuster_id, f"demo-{claim_id}")
            added += 1
    return added


def main() -> None:
    engine = make_engine(Settings().database_url)
    try:
        added = seed(engine)
    finally:
        engine.dispose()
    print(f"Demo claims added: {added}. Already there: {len(demo_claims()) - added}.")


if __name__ == "__main__":
    main()
