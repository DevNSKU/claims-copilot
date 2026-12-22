from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_engine, make_session_factory
from claims_copilot.domain.models import Claim, Payee, PayeeRole


def make_claim(**overrides: Any) -> Claim:
    values: dict[str, Any] = {
        "policy_number": "POL-12345678",
        "claimant_name": "Jordan Rivera",
        "loss_date": date(2026, 12, 1),
        "reported_amount": Decimal("12500.50"),
        "description": "Water damage to kitchen floor after a pipe burst.",
        "payees": [
            Payee(name="Jordan Rivera", role=PayeeRole.INSURED, share_percent=Decimal("66.67")),
            Payee(name="First Bank", role=PayeeRole.MORTGAGEE, share_percent=Decimal("33.33")),
        ],
    }
    return Claim(**(values | overrides))


@pytest.fixture
def repository(engine: Engine) -> PostgresClaimRepository:
    return PostgresClaimRepository(make_session_factory(engine))


def test_claim_survives_a_new_connection(
    repository: PostgresClaimRepository, test_database_url: str
) -> None:
    claim = repository.add(make_claim())

    other_engine = make_engine(test_database_url)
    other_repository = PostgresClaimRepository(make_session_factory(other_engine))
    stored = other_repository.get(claim.id)
    other_engine.dispose()

    assert stored == claim


def test_unknown_claim_returns_none(repository: PostgresClaimRepository) -> None:
    assert repository.get(uuid4()) is None


def test_list_returns_a_page_newest_first_with_the_full_total(
    repository: PostgresClaimRepository,
) -> None:
    start = datetime(2026, 12, 1, tzinfo=UTC)
    for n in range(5):
        repository.add(
            make_claim(claimant_name=f"Claimant {n}", created_at=start + timedelta(minutes=n))
        )

    items, total = repository.list(limit=2, offset=1)

    assert total == 5
    assert [claim.claimant_name for claim in items] == ["Claimant 3", "Claimant 2"]


@pytest.mark.parametrize(
    "change", ["reported_amount = -5", "status = 'UNKNOWN'", "policy_number = NULL"]
)
def test_database_refuses_bad_values(
    repository: PostgresClaimRepository, engine: Engine, change: str
) -> None:
    repository.add(make_claim())
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(f"UPDATE claims SET {change}"))


def test_failed_save_leaves_nothing_behind(
    repository: PostgresClaimRepository, engine: Engine
) -> None:
    claim = make_claim()
    bad_payee = claim.payees[1].model_copy(update={"share_percent": Decimal("150")})
    broken = claim.model_copy(update={"payees": [claim.payees[0], bad_payee]})

    with pytest.raises(IntegrityError):
        repository.add(broken)

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM claims")) == 0
        assert connection.scalar(text("SELECT count(*) FROM payees")) == 0
