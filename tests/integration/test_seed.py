from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import Engine, text

from claims_copilot import seed as seed_module
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.domain.models import ActorKind, ClaimStatus
from claims_copilot.seed import demo_claims, demo_id, demo_policies, seed

from .factories import make_claim


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0)


def test_seed_adds_one_claim_in_every_status(
    repository: PostgresClaimRepository, engine: Engine
) -> None:
    assert seed(engine) == 6

    claims, total = repository.list(limit=100, offset=0)
    assert total == 6
    assert {claim.status for claim in claims} == set(ClaimStatus)
    assert claims[0].claimant_name == "Jordan Rivera"
    assert claims[0].status == ClaimStatus.PROPOSED


def test_paid_demo_claim_has_payments_and_history(
    repository: PostgresClaimRepository, engine: Engine
) -> None:
    seed(engine)

    with engine.connect() as connection:
        amounts = connection.scalars(text("SELECT amount::text FROM payments ORDER BY amount"))
        assert list(amounts) == ["1750.00", "5250.00"]
    assert [event.action for event in repository.history(demo_id(1))] == [
        "claim_created",
        "status_changed",
        "status_changed",
        "decision_approved",
    ]


def test_second_run_adds_nothing_and_keeps_changes(
    repository: PostgresClaimRepository, engine: Engine
) -> None:
    own_claim = repository.add(make_claim())
    seed(engine)
    repository.change_status(demo_id(4), ClaimStatus.EXTRACTED, ActorKind.SYSTEM)
    events = count(engine, "audit_events")

    assert seed(engine) == 0

    changed = repository.get(demo_id(4))
    assert changed is not None and changed.status == ClaimStatus.EXTRACTED
    assert repository.get(own_claim.id) == own_claim
    assert count(engine, "claims") == 7
    assert count(engine, "users") == 1
    assert count(engine, "audit_events") == events


def test_two_runs_at_the_same_time_add_each_claim_once(engine: Engine) -> None:
    with ThreadPoolExecutor(max_workers=2) as pool:
        added = list(pool.map(seed, [engine, engine]))

    assert sorted(added) == [0, 6]
    assert count(engine, "claims") == 6


def test_failed_run_leaves_nothing_behind(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    demos, policies = demo_claims(), demo_policies()
    monkeypatch.setattr(seed_module, "demo_policies", lambda: policies)
    monkeypatch.setattr(seed_module, "demo_claims", lambda: [*demos[:2], None])

    with pytest.raises(AttributeError):
        seed(engine)

    assert count(engine, "claims") == 0
    assert count(engine, "users") == 0
    assert count(engine, "payments") == 0
    assert count(engine, "policies") == 0
