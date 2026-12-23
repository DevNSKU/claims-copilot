from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import sleep
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from claims_copilot.db import repositories
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.domain.models import ActorKind, Claim, ClaimStatus
from claims_copilot.domain.states import InvalidTransitionError, check_transition

from .factories import make_claim


@pytest.fixture
def proposed(repository: PostgresClaimRepository) -> Claim:
    claim = repository.add(make_claim())
    repository.change_status(claim.id, ClaimStatus.EXTRACTED, ActorKind.AI)
    repository.change_status(claim.id, ClaimStatus.PROPOSED, ActorKind.AI)
    return claim


def test_status_change_is_saved_with_its_history(
    repository: PostgresClaimRepository, proposed: Claim
) -> None:
    changed = repository.change_status(proposed.id, ClaimStatus.PAID, ActorKind.USER)

    stored = repository.get(proposed.id)
    assert stored is not None
    assert stored.status == ClaimStatus.PAID
    assert changed == stored
    assert [
        (event.actor_kind, event.action, event.before, event.after)
        for event in repository.history(proposed.id)
    ] == [
        ("system", "claim_created", None, {"status": "RECEIVED"}),
        ("ai", "status_changed", {"status": "RECEIVED"}, {"status": "EXTRACTED"}),
        ("ai", "status_changed", {"status": "EXTRACTED"}, {"status": "PROPOSED"}),
        ("user", "status_changed", {"status": "PROPOSED"}, {"status": "PAID"}),
    ]


def test_refused_change_leaves_status_and_history_alone(
    repository: PostgresClaimRepository,
) -> None:
    claim = repository.add(make_claim())

    with pytest.raises(InvalidTransitionError):
        repository.change_status(claim.id, ClaimStatus.PAID, ActorKind.USER)

    assert repository.get(claim.id) == claim
    assert len(repository.history(claim.id)) == 1


def test_unknown_claim_returns_none(repository: PostgresClaimRepository) -> None:
    assert repository.change_status(uuid4(), ClaimStatus.EXTRACTED, ActorKind.AI) is None


def test_status_is_not_saved_when_history_cannot_be_written(
    repository: PostgresClaimRepository, engine: Engine
) -> None:
    claim = repository.add(make_claim())
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events RENAME TO audit_events_hidden"))
    try:
        with pytest.raises(DBAPIError):
            repository.change_status(claim.id, ClaimStatus.EXTRACTED, ActorKind.AI)
    finally:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events_hidden RENAME TO audit_events"))

    assert repository.get(claim.id) == claim


def test_ten_changes_at_once_only_one_wins(
    repository: PostgresClaimRepository, proposed: Claim, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow_check(current: ClaimStatus, new: ClaimStatus) -> None:
        check_transition(current, new)
        sleep(0.2)

    monkeypatch.setattr(repositories, "check_transition", slow_check)
    barrier = Barrier(10)

    def approve(_: int) -> bool:
        barrier.wait()
        try:
            repository.change_status(proposed.id, ClaimStatus.PAID, ActorKind.USER)
        except InvalidTransitionError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(approve, range(10)))

    assert results.count(True) == 1
    assert len(repository.history(proposed.id)) == 4
