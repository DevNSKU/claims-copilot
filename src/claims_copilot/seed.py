"""Add synthetic demo policies, and demo claims for each status.

Safe to run again: policies and claims that are already there are kept.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from importlib.resources import files
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from claims_copilot.config import Settings
from claims_copilot.db.policies import PostgresPolicyRepository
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
from claims_copilot.domain.policies import Policy, PolicyForm
from claims_copilot.rag.chunking import split_form
from claims_copilot.rag.search import PostgresClauseSearch

SEED_LOCK = 20261223
DEMO_ADJUSTER = "alex.demo"
DEMO_FORM = PolicyForm(
    code="HO-DEMO",
    title="Demo Homeowners Policy",
    licence="MIT, written for this project",
)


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


def demo_policy(claim: Claim) -> Policy:
    assert claim.policy_number is not None and claim.claimant_name is not None
    banks = [payee.name for payee in claim.payees if payee.role == PayeeRole.MORTGAGEE]
    return Policy(
        policy_number=claim.policy_number,
        form_code=DEMO_FORM.code,
        insured_name=claim.claimant_name,
        mortgagee_name=banks[0] if banks else None,
        coverage_limit=Decimal("100000.00"),
        deductible=Decimal("1000.00"),
        start_date=date(2026, 1, 1),
        end_date=date(2027, 1, 1),
    )


def demo_policies() -> list[Policy]:
    """One policy for each demo claim, and those for the letters in data/claims."""
    letters = files("claims_copilot").joinpath("demo_policies.json").read_bytes()
    return [
        *(demo_policy(demo.claim) for demo in demo_claims()),
        *TypeAdapter(list[Policy]).validate_json(letters),
    ]


def add_policies(sessions: sessionmaker[Session]) -> None:
    PostgresPolicyRepository(sessions).add_missing(DEMO_FORM, demo_policies())
    wording = files("claims_copilot").joinpath("policy_wording", f"{DEMO_FORM.code}.md")
    clauses = split_form(wording.read_text(encoding="utf-8"))
    PostgresClauseSearch(sessions).add_form(DEMO_FORM.code, clauses)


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
    """Add what is missing in one transaction and return how many claims were added."""
    added = 0
    with engine.begin() as connection:
        connection.execute(select(func.pg_advisory_xact_lock(SEED_LOCK)))
        sessions = sessionmaker(connection, join_transaction_mode="create_savepoint")
        add_policies(sessions)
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
