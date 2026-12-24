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

from claims_copilot.assess.service import Assessor
from claims_copilot.config import Settings
from claims_copilot.db.assessments import AssessmentStore
from claims_copilot.db.policies import PostgresPolicyRepository
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_engine
from claims_copilot.db.users import PostgresUserStore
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
from claims_copilot.llm.demo import DemoProvider
from claims_copilot.rag.chunking import split_form
from claims_copilot.rag.embed import Embedder, load_embedder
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
    read: bool = False
    assessed: bool = False
    decision: DecisionRequest | None = None


def demo_id(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


def payee(name: str, role: PayeeRole, share: str) -> Payee:
    return Payee(name=name, role=role, share_percent=Decimal(share))


def demo_claims() -> list[DemoClaim]:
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
            assessed=True,
            decision=DecisionRequest(action=DecisionAction.APPROVE, proposal_version=1),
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
            assessed=True,
            decision=DecisionRequest(
                action=DecisionAction.REJECT,
                proposal_version=1,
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
            assessed=True,
            decision=DecisionRequest(
                action=DecisionAction.REQUEST_INFO,
                proposal_version=1,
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
            read=True,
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
            assessed=True,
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


def add_policies(sessions: sessionmaker[Session], embedder: Embedder | None = None) -> None:
    PostgresPolicyRepository(sessions).add_missing(DEMO_FORM, demo_policies())
    wording = files("claims_copilot").joinpath("policy_wording", f"{DEMO_FORM.code}.md")
    clauses = split_form(wording.read_text(encoding="utf-8"))
    search = PostgresClauseSearch(sessions, embedder)
    search.add_form(DEMO_FORM.code, clauses)
    search.add_embeddings()


def add_users(sessions: sessionmaker[Session]) -> UUID:
    """The demo people. Their keys are public, so they are only for a local demo."""
    users = PostgresUserStore(sessions)
    adjuster_id = users.add_missing(DEMO_ADJUSTER, "Alex Demo", UserRole.ADJUSTER)
    viewer_id = users.add_missing("vic.demo", "Vic Demo", UserRole.VIEWER)
    admin_id = users.add_missing("sara.demo", "Sara Demo", UserRole.ADMIN)
    users.add_key(admin_id, "demo-admin-key")
    users.add_key(adjuster_id, "demo-adjuster-key")
    users.add_key(viewer_id, "demo-viewer-key")
    return adjuster_id


def seed(engine: Engine, embedder: Embedder | None = None) -> int:
    """Add what is missing in one transaction and return how many claims were added."""
    added = 0
    with engine.begin() as connection:
        connection.execute(select(func.pg_advisory_xact_lock(SEED_LOCK)))
        sessions = sessionmaker(connection, join_transaction_mode="create_savepoint")
        add_policies(sessions, embedder)
        repository = PostgresClaimRepository(sessions)
        adjuster_id = add_users(sessions)
        assessor = Assessor(
            repository,
            PostgresPolicyRepository(sessions),
            PostgresClauseSearch(sessions, embedder),
            AssessmentStore(sessions),
            DemoProvider(),
        )
        for demo in demo_claims():
            claim_id = demo.claim.id
            if repository.get(claim_id) is not None:
                continue
            repository.add(demo.claim)
            if demo.read:
                repository.change_status(claim_id, ClaimStatus.EXTRACTED, ActorKind.SYSTEM)
            if demo.assessed:
                assessment = assessor.assessments.start(claim_id)
                assert assessment is not None
                assessor.run(assessment)
            if demo.decision is not None:
                repository.decide(claim_id, demo.decision, adjuster_id, f"demo-{claim_id}")
            added += 1
    return added


def main() -> None:
    settings = Settings()
    engine = make_engine(settings.database_url)
    try:
        added = seed(engine, load_embedder(settings.search_model))
    finally:
        engine.dispose()
    print(f"Demo claims added: {added}. Already there: {len(demo_claims()) - added}.")


if __name__ == "__main__":
    main()
