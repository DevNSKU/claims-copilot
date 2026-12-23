from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.domain.models import ActorKind, Claim, ClaimStatus
from claims_copilot.domain.states import DecisionRequiredError, InvalidTransitionError

from .factories import make_claim


def test_status_change_is_saved_with_its_history(
    repository: PostgresClaimRepository, proposed: Claim
) -> None:
    changed = repository.change_status(proposed.id, ClaimStatus.NEEDS_INFO, ActorKind.SYSTEM)

    stored = repository.get(proposed.id)
    assert stored is not None
    assert stored.status == ClaimStatus.NEEDS_INFO
    assert changed == stored
    assert [
        (event.actor_kind, event.action, event.before, event.after)
        for event in repository.history(proposed.id)
    ] == [
        ("system", "claim_created", None, {"status": "RECEIVED"}),
        ("ai", "status_changed", {"status": "RECEIVED"}, {"status": "EXTRACTED"}),
        ("ai", "status_changed", {"status": "EXTRACTED"}, {"status": "PROPOSED"}),
        ("system", "status_changed", {"status": "PROPOSED"}, {"status": "NEEDS_INFO"}),
    ]


def test_refused_change_leaves_status_and_history_alone(
    repository: PostgresClaimRepository,
) -> None:
    claim = repository.add(make_claim())

    with pytest.raises(InvalidTransitionError):
        repository.change_status(claim.id, ClaimStatus.PROPOSED, ActorKind.AI)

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


@pytest.mark.parametrize("final", [ClaimStatus.PAID, ClaimStatus.REJECTED])
def test_final_status_needs_a_decision(
    repository: PostgresClaimRepository, proposed: Claim, final: ClaimStatus
) -> None:
    with pytest.raises(DecisionRequiredError):
        repository.change_status(proposed.id, final, ActorKind.AI)

    assert repository.get(proposed.id) == proposed.model_copy(
        update={"status": ClaimStatus.PROPOSED}
    )
