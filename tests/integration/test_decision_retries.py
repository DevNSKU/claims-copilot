from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from time import sleep
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from claims_copilot.db import repositories
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.tables import UserRow
from claims_copilot.domain.idempotency import IdempotencyKeyReusedError
from claims_copilot.domain.models import (
    ActorKind,
    Claim,
    ClaimStatus,
    DecisionAction,
    DecisionRequest,
    DecisionResult,
)
from claims_copilot.domain.states import InvalidTransitionError, check_transition

from .factories import make_claim

APPROVE = DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("10000.00"))
REQUEST_INFO = DecisionRequest(action=DecisionAction.REQUEST_INFO, reason="Send the invoice")
KEY = "first-click"


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


@pytest.fixture
def slow_decisions(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow_check(current: ClaimStatus, new: ClaimStatus) -> None:
        check_transition(current, new)
        sleep(0.2)

    monkeypatch.setattr(repositories, "check_transition", slow_check)


@pytest.fixture
def second_proposed(repository: PostgresClaimRepository) -> Claim:
    claim = repository.add(make_claim())
    repository.change_status(claim.id, ClaimStatus.EXTRACTED, ActorKind.AI)
    repository.change_status(claim.id, ClaimStatus.PROPOSED, ActorKind.AI)
    return claim


def test_retry_returns_the_first_result_and_adds_nothing(
    repository: PostgresClaimRepository, engine: Engine, proposed: Claim, adjuster_id: UUID
) -> None:
    first = repository.decide(proposed.id, APPROVE, adjuster_id, KEY)
    history = repository.history(proposed.id)

    retry = repository.decide(proposed.id, APPROVE, adjuster_id, KEY)

    assert first is not None
    assert retry == first
    assert count(engine, "decisions") == 1
    assert count(engine, "payments") == 2
    assert repository.history(proposed.id) == history


def test_ten_clicks_with_one_key_all_get_the_same_result(
    repository: PostgresClaimRepository,
    engine: Engine,
    proposed: Claim,
    adjuster_id: UUID,
    slow_decisions: None,
) -> None:
    barrier = Barrier(10)

    def click(_: int) -> DecisionResult | None:
        barrier.wait()
        return repository.decide(proposed.id, APPROVE, adjuster_id, KEY)

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(click, range(10)))

    assert results[0] is not None
    assert all(result == results[0] for result in results)
    assert count(engine, "decisions") == 1
    assert count(engine, "payments") == 2


def test_late_retry_does_not_act_on_a_claim_that_moved_on(
    repository: PostgresClaimRepository, engine: Engine, proposed: Claim, adjuster_id: UUID
) -> None:
    first = repository.decide(proposed.id, REQUEST_INFO, adjuster_id, KEY)
    for status in (ClaimStatus.RECEIVED, ClaimStatus.EXTRACTED, ClaimStatus.PROPOSED):
        repository.change_status(proposed.id, status, ActorKind.SYSTEM)

    assert repository.decide(proposed.id, REQUEST_INFO, adjuster_id, KEY) == first

    claim = repository.get(proposed.id)
    assert claim is not None
    assert claim.status == ClaimStatus.PROPOSED
    assert count(engine, "decisions") == 1


def test_new_key_on_a_decided_claim_is_refused(
    repository: PostgresClaimRepository, proposed: Claim, adjuster_id: UUID
) -> None:
    repository.decide(proposed.id, APPROVE, adjuster_id, KEY)

    with pytest.raises(InvalidTransitionError):
        repository.decide(proposed.id, APPROVE, adjuster_id, "second-click")


def test_same_key_with_a_different_amount_is_refused(
    repository: PostgresClaimRepository, engine: Engine, proposed: Claim, adjuster_id: UUID
) -> None:
    repository.decide(proposed.id, APPROVE, adjuster_id, KEY)
    changed = DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("9000.00"))

    with pytest.raises(IdempotencyKeyReusedError):
        repository.decide(proposed.id, changed, adjuster_id, KEY)

    assert count(engine, "decisions") == 1


def test_same_key_from_another_user_is_refused(
    repository: PostgresClaimRepository, engine: Engine, proposed: Claim, adjuster_id: UUID
) -> None:
    other_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(UserRow(id=other_id, username="b.chen", display_name="Bo", role="adjuster"))
    repository.decide(proposed.id, APPROVE, adjuster_id, KEY)

    with pytest.raises(IdempotencyKeyReusedError):
        repository.decide(proposed.id, APPROVE, other_id, KEY)


def test_same_key_on_two_claims_at_once_decides_only_one(
    repository: PostgresClaimRepository,
    engine: Engine,
    proposed: Claim,
    second_proposed: Claim,
    adjuster_id: UUID,
    slow_decisions: None,
) -> None:
    barrier = Barrier(2)

    def decide(claim: Claim) -> bool:
        barrier.wait()
        try:
            repository.decide(claim.id, APPROVE, adjuster_id, KEY)
        except IdempotencyKeyReusedError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(decide, [proposed, second_proposed]))

    assert results.count(True) == 1
    assert count(engine, "decisions") == 1
    assert count(engine, "payments") == 2


def test_refused_decision_does_not_use_up_the_key(
    repository: PostgresClaimRepository, engine: Engine, adjuster_id: UUID
) -> None:
    claim = repository.add(make_claim())
    with pytest.raises(InvalidTransitionError):
        repository.decide(claim.id, APPROVE, adjuster_id, KEY)
    assert count(engine, "idempotency_keys") == 0

    repository.change_status(claim.id, ClaimStatus.EXTRACTED, ActorKind.AI)
    repository.change_status(claim.id, ClaimStatus.PROPOSED, ActorKind.AI)
    result = repository.decide(claim.id, APPROVE, adjuster_id, KEY)

    assert result is not None
    assert result.claim.status == ClaimStatus.PAID


@pytest.mark.parametrize("key", ["", "k" * 201])
def test_key_must_have_a_sensible_length(
    repository: PostgresClaimRepository, proposed: Claim, adjuster_id: UUID, key: str
) -> None:
    with pytest.raises(IntegrityError, match="ck_idempotency_keys_key_length"):
        repository.decide(proposed.id, APPROVE, adjuster_id, key)
