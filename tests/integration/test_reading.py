from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from sqlalchemy import Engine

from claims_copilot.db.repositories import NoDocumentError, PostgresClaimRepository
from claims_copilot.domain.models import (
    ActorKind,
    Claim,
    ClaimStatus,
    DecisionAction,
    DecisionRequest,
    Payee,
    PayeeRole,
)
from claims_copilot.domain.states import DecisionRefusedError, WrongStatusError
from claims_copilot.ingest.document import read_upload
from claims_copilot.ingest.extract import extract_claim
from claims_copilot.ingest.service import read_claim
from claims_copilot.llm.base import LLMError, Reply, Tool
from claims_copilot.llm.fake import FakeProvider

from .conftest import alembic_config
from .factories import make_claim

TODAY = date(2026, 12, 23)
LETTER = """\
My policy number is POL-12345678. A pipe burst on 2026-12-01 and flooded the kitchen.
The total cost is $12,500.00. Please pay Jordan Rivera and Example Bank.
"""


def found(value: str | None, evidence: str | None) -> dict[str, Any]:
    return {"value": value, "evidence": evidence}


def reply(**changes: Any) -> Reply:
    answer = {
        "policy_number": found("POL-12345678", "POL-12345678"),
        "claimant_name": found("Jordan Rivera", "Jordan Rivera"),
        "loss_date": found("2026-12-01", "2026-12-01"),
        "reported_amount": found("12500.00", "$12,500.00"),
        "description": found("A pipe burst.", "A pipe burst"),
        "payee_names": [found(name, name) for name in ("Jordan Rivera", "Example Bank")],
    }
    return Reply(answer | changes, input_tokens=1000, output_tokens=100, model="test-model")


@pytest.fixture
def uploaded(repository: PostgresClaimRepository) -> Claim:
    return repository.add(Claim(), read_upload("letter.txt", LETTER.encode()))


def read(repository: PostgresClaimRepository, claim: Claim, *replies: Reply) -> Claim:
    result = read_claim(claim.id, repository, FakeProvider(replies), TODAY)
    assert result is not None
    return result


def test_good_answer_fills_in_the_claim(
    repository: PostgresClaimRepository, uploaded: Claim
) -> None:
    claim = read(repository, uploaded, reply())

    assert claim.status == ClaimStatus.EXTRACTED
    assert claim.version == 2
    assert claim.policy_number == "POL-12345678"
    assert claim.claimant_name == "Jordan Rivera"
    assert claim.loss_date == date(2026, 12, 1)
    assert claim.reported_amount == Decimal("12500.00")
    assert claim.description == "A pipe burst."
    assert claim.payees == [
        Payee(name="Jordan Rivera", role=PayeeRole.INSURED),
        Payee(name="Example Bank"),
    ]
    assert claim.extraction is not None and claim.extraction.fields is not None
    assert claim.extraction.fields.reported_amount.evidence == "$12,500.00"
    assert repository.get(uploaded.id) == claim


def test_reading_is_written_to_the_history(
    repository: PostgresClaimRepository, uploaded: Claim
) -> None:
    read(repository, uploaded, Reply(None, 500, 50), reply())

    event = repository.history(uploaded.id)[-1]

    assert event.actor_kind == ActorKind.AI
    assert event.before == {"status": "RECEIVED"}
    assert event.after == {
        "status": "EXTRACTED",
        "missing": [],
        "problems": [],
        "model": "test-model",
        "input_tokens": 1500,
        "output_tokens": 150,
    }


def test_single_payee_gets_everything(repository: PostgresClaimRepository, uploaded: Claim) -> None:
    names = [found("Jordan Rivera", "Jordan Rivera")] * 2

    claim = read(repository, uploaded, reply(payee_names=names))

    assert claim.payees == [
        Payee(name="Jordan Rivera", role=PayeeRole.INSURED, share_percent=Decimal("100"))
    ]


def test_missing_detail_is_listed_and_the_rest_is_kept(
    repository: PostgresClaimRepository, uploaded: Claim
) -> None:
    claim = read(repository, uploaded, reply(reported_amount=found(None, None)))

    assert claim.status == ClaimStatus.NEEDS_INFO
    assert claim.reported_amount is None
    assert claim.policy_number == "POL-12345678"
    assert claim.extraction is not None
    assert claim.extraction.missing == ["reported_amount"]


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        (reply(reported_amount=found("99000", "$99,000")), "evidence is not in the document"),
        (reply(description=found("a" * 5001, "A pipe burst")), "at most 5000 characters"),
        (reply(claimant_name=found("Jordan\x00", "Jordan")), "cannot be saved"),
        (Reply(None), "record_claim was not called"),
    ],
    ids=["made-up quote", "too long", "bad character", "no answer"],
)
def test_wrong_answer_twice_fills_in_nothing(
    repository: PostgresClaimRepository, uploaded: Claim, bad: Reply, problem: str
) -> None:
    claim = read(repository, uploaded, bad, bad)

    assert claim.status == ClaimStatus.NEEDS_INFO
    assert claim.policy_number is None
    assert claim.payees == []
    assert claim.extraction is not None
    assert problem in claim.extraction.problems[0]
    assert repository.get(uploaded.id) == claim


def test_claim_cannot_be_approved_until_shares_are_decided(
    repository: PostgresClaimRepository, uploaded: Claim, adjuster_id: UUID
) -> None:
    read(repository, uploaded, reply())
    repository.change_status(uploaded.id, ClaimStatus.PROPOSED, ActorKind.AI)
    approve = DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("100"))

    with pytest.raises(DecisionRefusedError, match="a role and a share"):
        repository.decide(uploaded.id, approve, adjuster_id, "key")

    claim = repository.get(uploaded.id)
    assert claim is not None
    assert claim.status == ClaimStatus.PROPOSED
    assert repository.payments(uploaded.id) == []


def test_claim_is_not_read_twice(repository: PostgresClaimRepository, uploaded: Claim) -> None:
    claim = read(repository, uploaded, reply())

    with pytest.raises(WrongStatusError, match="This one is EXTRACTED"):
        read(repository, uploaded)
    with pytest.raises(WrongStatusError):
        repository.save_extraction(
            uploaded.id, extract_claim(LETTER, FakeProvider([reply()]), TODAY)
        )

    assert repository.get(uploaded.id) == claim


def test_second_reading_replaces_the_payees(
    repository: PostgresClaimRepository, uploaded: Claim
) -> None:
    read(repository, uploaded, reply(reported_amount=found(None, None)))
    repository.change_status(uploaded.id, ClaimStatus.RECEIVED, ActorKind.SYSTEM)

    claim = read(repository, uploaded, reply())

    assert claim.status == ClaimStatus.EXTRACTED
    assert [payee.name for payee in claim.payees] == ["Jordan Rivera", "Example Bank"]


def test_claim_without_a_file_cannot_be_read(repository: PostgresClaimRepository) -> None:
    with pytest.raises(NoDocumentError):
        read(repository, repository.add(make_claim()))


def test_failed_ai_call_changes_nothing(
    repository: PostgresClaimRepository, uploaded: Claim
) -> None:
    class BrokenProvider:
        def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
            raise LLMError("no connection")

    with pytest.raises(LLMError):
        read_claim(uploaded.id, repository, BrokenProvider(), TODAY)

    assert repository.get(uploaded.id) == uploaded
    assert len(repository.history(uploaded.id)) == 1


def test_migration_keeps_existing_claims(
    repository: PostgresClaimRepository, engine: Engine, test_database_url: str
) -> None:
    saved = repository.add(make_claim())
    config = alembic_config(test_database_url)
    engine.dispose()

    command.downgrade(config, "0006")
    command.upgrade(config, "head")

    assert repository.get(saved.id) == saved
    command.check(config)
