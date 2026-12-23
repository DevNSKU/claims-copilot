from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import sleep
from uuid import UUID

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from claims_copilot.db import repositories
from claims_copilot.db.repositories import PostgresClaimRepository, first_claims_with_same_file
from claims_copilot.domain.idempotency import IdempotencyKeyReusedError, new_claim_hash
from claims_copilot.domain.models import ActorKind, Claim, ClaimStatus
from claims_copilot.ingest.document import read_upload

from .conftest import alembic_config

LETTER = b"A pipe burst."
KEY = "first-try"


def send(
    repository: PostgresClaimRepository, content: bytes = LETTER, key: str = KEY
) -> tuple[Claim, bool]:
    upload = read_upload("letter.txt", content)
    return repository.add_once(Claim(), upload, key, new_claim_hash(upload.document))


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


@pytest.fixture
def slow_saving(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(session: Session, claim_ids: Sequence[UUID]) -> dict[UUID, str]:
        sleep(0.2)
        return first_claims_with_same_file(session, claim_ids)

    monkeypatch.setattr(repositories, "first_claims_with_same_file", slow)


def test_retry_returns_the_first_claim_even_after_it_changed(
    repository: PostgresClaimRepository, engine: Engine
) -> None:
    first, is_new = send(repository)
    repository.change_status(first.id, ClaimStatus.NEEDS_INFO, ActorKind.AI)

    assert is_new
    assert send(repository) == (first, False)
    assert count(engine, "claims") == 1
    assert count(engine, "claim_documents") == 1


def test_eight_tries_at_once_make_one_claim(
    repository: PostgresClaimRepository, engine: Engine, slow_saving: None
) -> None:
    barrier = Barrier(8)

    def click(_: int) -> tuple[Claim, bool]:
        barrier.wait()
        return send(repository)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(click, range(8)))

    assert len({claim.id for claim, _ in results}) == 1
    assert [is_new for _, is_new in results].count(True) == 1
    assert count(engine, "claims") == 1
    assert count(engine, "audit_events") == 1


def test_same_key_for_two_files_at_once_saves_only_one(
    repository: PostgresClaimRepository, engine: Engine, slow_saving: None
) -> None:
    barrier = Barrier(2)

    def click(content: bytes) -> bool:
        barrier.wait()
        try:
            send(repository, content)
        except IdempotencyKeyReusedError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(click, [LETTER, b"Another letter."]))

    assert sorted(results) == [False, True]
    assert count(engine, "claims") == 1


def test_new_key_makes_a_new_claim_with_a_warning(repository: PostgresClaimRepository) -> None:
    send(repository)

    second, is_new = send(repository, key="second-try")

    assert is_new
    assert len(second.warnings) == 1


def test_migration_goes_down_and_up_with_keys_saved(
    repository: PostgresClaimRepository, engine: Engine, test_database_url: str
) -> None:
    first, _ = send(repository)
    config = alembic_config(test_database_url)

    command.downgrade(config, "0007")
    command.upgrade(config, "head")

    assert repository.get(first.id) == first
    command.check(config)
