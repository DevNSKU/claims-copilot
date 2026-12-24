from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import IntegrityError

from claims_copilot.db.policies import PostgresPolicyRepository
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_session_factory
from claims_copilot.domain.models import Claim, ClaimWarning, WarningCode
from claims_copilot.domain.policies import Policy, PolicyForm
from claims_copilot.ingest.document import read_upload
from claims_copilot.seed import DEMO_FORM, demo_policies, seed

from .factories import make_claim

NOT_FOUND = ClaimWarning(code=WarningCode.POLICY_NOT_FOUND)
NOT_ACTIVE = ClaimWarning(code=WarningCode.POLICY_NOT_ACTIVE)


def make_policy(**overrides: Any) -> Policy:
    values: dict[str, Any] = {
        "policy_number": "POL-12345678",
        "form_code": DEMO_FORM.code,
        "insured_name": "Jordan Rivera",
        "mortgagee_name": "First Bank",
        "coverage_limit": Decimal("100000.00"),
        "deductible": Decimal("1000.00"),
        "start_date": date(2026, 1, 1),
        "end_date": date(2027, 1, 1),
    }
    return Policy(**(values | overrides))


@pytest.fixture
def policies(engine: Engine) -> PostgresPolicyRepository:
    return PostgresPolicyRepository(make_session_factory(engine))


def test_saved_policy_is_returned_as_it_was(policies: PostgresPolicyRepository) -> None:
    policy = make_policy()

    assert policies.add_missing(DEMO_FORM, [policy]) == 1
    assert policies.get("POL-12345678") == policy
    assert policies.get("POL-99999999") is None


def test_adding_again_keeps_the_policy_that_is_there(policies: PostgresPolicyRepository) -> None:
    policies.add_missing(DEMO_FORM, [make_policy()])
    other = make_policy(policy_number="POL-00000002")

    assert policies.add_missing(DEMO_FORM, [make_policy(insured_name="Someone Else"), other]) == 1
    assert policies.get("POL-12345678") == make_policy()


def test_a_policy_must_use_the_form_it_is_added_with(policies: PostgresPolicyRepository) -> None:
    other_form = PolicyForm(code="OTHER", title="Other", licence="MIT")

    with pytest.raises(ValueError, match="POL-12345678"):
        policies.add_missing(other_form, [make_policy()])


@pytest.mark.parametrize(
    "change",
    [
        "coverage_limit = 0",
        "deductible = -1",
        "currency = 'EUR'",
        "end_date = start_date",
        "policy_number = 'POL-00000002'",
    ],
)
def test_database_refuses_impossible_policies(
    engine: Engine, policies: PostgresPolicyRepository, change: str
) -> None:
    policies.add_missing(DEMO_FORM, [make_policy(), make_policy(policy_number="POL-00000002")])

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(f"UPDATE policies SET {change} WHERE policy_number = 'POL-12345678'")
        )


def test_every_claim_gets_its_own_policy_warnings(
    repository: PostgresClaimRepository, policies: PostgresPolicyRepository
) -> None:
    policies.add_missing(DEMO_FORM, [make_policy()])
    covered = repository.add(make_claim())
    too_early = repository.add(make_claim(loss_date=date(2025, 12, 31)))
    unknown = repository.add(make_claim(policy_number="POL-99999999"))
    not_read = repository.add(Claim(), read_upload("a.txt", b"A pipe burst."))

    assert [claim.warnings for claim in (covered, too_early, unknown, not_read)] == [
        [],
        [NOT_ACTIVE],
        [NOT_FOUND],
        [],
    ]
    assert repository.get(too_early.id) == too_early
    assert repository.list(limit=10, offset=0)[0] == [not_read, unknown, too_early, covered]


def test_warning_goes_away_when_the_policy_is_added(
    repository: PostgresClaimRepository, policies: PostgresPolicyRepository
) -> None:
    claim = repository.add(make_claim())
    assert claim.warnings == [NOT_FOUND]

    policies.add_missing(DEMO_FORM, [make_policy()])

    changed = repository.get(claim.id)
    assert changed is not None and changed.warnings == []


def test_a_longer_list_does_not_need_more_queries(
    engine: Engine, repository: PostgresClaimRepository
) -> None:
    statements: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def remember(_c: Any, _cur: Any, statement: str, *_rest: Any) -> None:
        statements.append(statement)

    counts = []
    for number in range(2):
        for extra in range(3):
            repository.add(make_claim(policy_number=f"POL-0000000{number * 3 + extra}"))
        statements.clear()
        repository.list(limit=100, offset=0)
        counts.append(len(statements))

    assert counts[0] == counts[1]


def test_seed_adds_a_policy_for_every_demo_claim(
    engine: Engine, repository: PostgresClaimRepository, policies: PostgresPolicyRepository
) -> None:
    seed(engine)

    claims, _ = repository.list(limit=100, offset=0)
    assert [claim.warnings for claim in claims] == [[]] * 6
    expected = demo_policies()
    assert len(expected) == 43
    assert [policies.get(policy.policy_number) for policy in expected] == expected
