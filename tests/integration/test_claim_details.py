from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.domain.models import (
    ActorKind,
    Claim,
    ClaimStatus,
    DecisionAction,
    DecisionRequest,
)

from .conftest import alembic_config
from .factories import make_claim


def number(claim: Claim) -> int:
    assert claim.claim_number is not None
    prefix, digits = claim.claim_number.split("-")
    assert prefix == "CLM"
    return int(digits)


def test_claims_saved_at_the_same_time_get_different_numbers(
    repository: PostgresClaimRepository,
) -> None:
    with ThreadPoolExecutor(max_workers=5) as pool:
        claims = list(pool.map(repository.add, [make_claim() for _ in range(20)]))

    assert len({number(claim) for claim in claims}) == 20


def test_later_claim_gets_a_higher_number(repository: PostgresClaimRepository) -> None:
    first = repository.add(make_claim())
    second = repository.add(make_claim())

    assert number(second) > number(first)


def test_every_change_raises_the_version_and_updated_at(
    repository: PostgresClaimRepository, adjuster_id: UUID
) -> None:
    saved = repository.add(make_claim())
    extracted = repository.change_status(saved.id, ClaimStatus.EXTRACTED, ActorKind.AI)
    proposed = repository.change_status(saved.id, ClaimStatus.PROPOSED, ActorKind.AI)
    request = DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("100"))
    result = repository.decide(saved.id, request, adjuster_id, "key-1")
    assert extracted and proposed and result

    steps = [saved, extracted, proposed, result.claim]
    assert [claim.version for claim in steps] == [1, 2, 3, 4]
    times = [claim.updated_at for claim in steps]
    assert times == sorted(set(times))
    assert {claim.claim_number for claim in steps} == {saved.claim_number}
    assert repository.get(saved.id) == result.claim


def test_retried_decision_does_not_raise_the_version(
    repository: PostgresClaimRepository, proposed: Claim, adjuster_id: UUID
) -> None:
    request = DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("100"))
    for _ in range(2):
        repository.decide(proposed.id, request, adjuster_id, "key-1")

    stored = repository.get(proposed.id)
    assert stored is not None and stored.version == 4


@pytest.mark.parametrize("change", ["version = 0", "currency = 'EUR'", "claim_number = NULL"])
def test_database_refuses_bad_details(
    repository: PostgresClaimRepository, engine: Engine, change: str
) -> None:
    repository.add(make_claim())
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(f"UPDATE claims SET {change}"))


def test_migration_numbers_existing_claims_oldest_first(
    repository: PostgresClaimRepository, test_database_url: str
) -> None:
    newer = repository.add(make_claim(created_at=datetime(2026, 12, 2, tzinfo=UTC)))
    older = repository.add(make_claim(created_at=datetime(2026, 12, 1, tzinfo=UTC)))
    repository.change_status(older.id, ClaimStatus.EXTRACTED, ActorKind.AI)

    config = alembic_config(test_database_url)
    try:
        command.downgrade(config, "0004")
    finally:
        command.upgrade(config, "head")

    new = repository.add(make_claim())
    claims = [repository.get(claim.id) for claim in (older, newer, new)]
    assert [claim.claim_number for claim in claims if claim] == ["CLM-1001", "CLM-1002", "CLM-1003"]
    assert claims[0] is not None
    assert claims[0].updated_at == repository.history(older.id)[-1].at
