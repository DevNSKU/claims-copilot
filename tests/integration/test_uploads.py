from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import IntegrityError

from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_session_factory
from claims_copilot.db.tables import ClaimDocumentRow
from claims_copilot.domain.models import (
    ActorKind,
    Claim,
    ClaimStatus,
    ClaimWarning,
    DocumentKind,
    WarningCode,
)
from claims_copilot.domain.states import MissingDetailsError
from claims_copilot.ingest.document import StoredFile, read_upload

from .conftest import alembic_config
from .factories import make_claim

LETTER = "Café flooded.\n".encode()


def test_claim_and_its_file_are_saved_together(
    repository: PostgresClaimRepository, engine: Engine
) -> None:
    saved = repository.add(Claim(), read_upload("letter.txt", LETTER))

    assert repository.get(saved.id) == saved
    assert repository.list(limit=10, offset=0) == ([saved], 1)
    assert saved.claim_number is not None
    with make_session_factory(engine)() as session:
        row = session.scalars(select(ClaimDocumentRow)).one()
        assert row.claim_id == saved.id
        assert row.content == LETTER
        assert row.plain_text == LETTER.decode()


def test_empty_claim_can_ask_for_information_but_cannot_move_on(
    repository: PostgresClaimRepository,
) -> None:
    claim = repository.add(Claim(), read_upload("letter.txt", LETTER))

    with pytest.raises(MissingDetailsError, match="policy_number"):
        repository.change_status(claim.id, ClaimStatus.EXTRACTED, ActorKind.AI)

    assert repository.get(claim.id) == claim
    waiting = repository.change_status(claim.id, ClaimStatus.NEEDS_INFO, ActorKind.AI)
    assert waiting is not None
    assert waiting.status == ClaimStatus.NEEDS_INFO


def test_claim_without_payees_cannot_move_on(repository: PostgresClaimRepository) -> None:
    claim = repository.add(make_claim(payees=[]))

    with pytest.raises(MissingDetailsError, match="payees"):
        repository.change_status(claim.id, ClaimStatus.EXTRACTED, ActorKind.AI)


def test_failed_file_save_leaves_no_claim_behind(
    repository: PostgresClaimRepository, engine: Engine
) -> None:
    upload = read_upload("letter.txt", LETTER)
    repository.add(Claim(), upload)

    with pytest.raises(IntegrityError):
        repository.add(Claim(), upload)

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM claims")) == 1


def test_migration_keeps_existing_claims(
    repository: PostgresClaimRepository, test_database_url: str
) -> None:
    saved = repository.add(make_claim())
    config = alembic_config(test_database_url)

    command.downgrade(config, "0005")
    command.upgrade(config, "head")

    assert repository.get(saved.id) == saved
    command.check(config)


def test_stored_file_is_the_exact_file(repository: PostgresClaimRepository) -> None:
    claim = repository.add(Claim(), read_upload("letter.txt", LETTER))
    without_file = repository.add(make_claim())
    assert claim.claim_number is not None

    assert repository.stored_file(claim.id) == StoredFile(
        claim.claim_number, DocumentKind.TEXT, LETTER
    )
    assert repository.stored_file(without_file.id) is None
    assert repository.stored_file(uuid4()) is None


def test_every_copy_points_to_the_first_claim(repository: PostgresClaimRepository) -> None:
    first, second, third = (
        repository.add(Claim(), read_upload(f"{name}.txt", LETTER)) for name in "abc"
    )
    other = repository.add(Claim(), read_upload("a.txt", b"Another letter."))
    assert first.claim_number is not None
    warning = ClaimWarning(code=WarningCode.DUPLICATE_DOCUMENT, claim_number=first.claim_number)

    assert [first.warnings, second.warnings, third.warnings] == [[], [warning], [warning]]
    assert other.warnings == []
    assert repository.get(first.id) == first
    assert repository.get(third.id) == third
    assert repository.list(limit=10, offset=0) == ([other, third, second, first], 4)


def test_warning_stays_when_the_claim_changes(repository: PostgresClaimRepository) -> None:
    repository.add(Claim(), read_upload("letter.txt", LETTER))
    copy = repository.add(Claim(), read_upload("letter.txt", LETTER))

    changed = repository.change_status(copy.id, ClaimStatus.NEEDS_INFO, ActorKind.AI)

    assert changed is not None
    assert changed.warnings == copy.warnings != []
