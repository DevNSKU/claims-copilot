from datetime import UTC, date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from claims_copilot.domain.models import Claim, ClaimCreate, ClaimStatus, PayeeRole


def payee(name: str, share: str, role: str = "insured") -> dict[str, Any]:
    return {"name": name, "role": role, "share_percent": share}


def claim_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "policy_number": "POL-12345678",
        "claimant_name": "Jordan Rivera",
        "loss_date": date.today() - timedelta(days=3),
        "reported_amount": "12500.00",
        "description": "Water damage to kitchen floor after a pipe burst.",
        "payees": [payee("Jordan Rivera", "100")],
    }
    data.update(overrides)
    return data


def test_valid_claim_is_accepted() -> None:
    claim = ClaimCreate(**claim_data())
    assert claim.reported_amount == Decimal("12500.00")
    assert claim.payees[0].role is PayeeRole.INSURED


def test_future_loss_date_is_rejected() -> None:
    with pytest.raises(ValidationError, match="loss date cannot be in the future"):
        ClaimCreate(**claim_data(loss_date=date.today() + timedelta(days=1)))


@pytest.mark.parametrize("amount", ["-100.00", "0", "0.00"])
def test_non_positive_amount_is_rejected(amount: str) -> None:
    with pytest.raises(ValidationError):
        ClaimCreate(**claim_data(reported_amount=amount))


def test_amount_with_three_decimals_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ClaimCreate(**claim_data(reported_amount="10.005"))


def test_shares_not_adding_to_100_are_rejected() -> None:
    payees = [payee("Jordan Rivera", "60"), payee("First Bank", "30", "mortgagee")]
    with pytest.raises(ValidationError, match="must add up to 100, got 90"):
        ClaimCreate(**claim_data(payees=payees))


def test_three_way_split_adding_to_exactly_100_is_accepted() -> None:
    payees = [
        payee("Jordan Rivera", "33.33"),
        payee("First Bank", "33.33", "mortgagee"),
        payee("Acme Repairs", "33.34", "contractor"),
    ]
    claim = ClaimCreate(**claim_data(payees=payees))
    assert sum(p.share_percent for p in claim.payees) == Decimal("100")


def test_no_payees_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ClaimCreate(**claim_data(payees=[]))


@pytest.mark.parametrize("number", ["POL-1234567", "POL-123456789", "pol-12345678", "12345678"])
def test_bad_policy_number_is_rejected(number: str) -> None:
    with pytest.raises(ValidationError):
        ClaimCreate(**claim_data(policy_number=number))


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ClaimCreate(**claim_data(status="PAID"))


def test_stored_claim_gets_id_status_and_utc_timestamp() -> None:
    claim = Claim(**claim_data())
    assert claim.status is ClaimStatus.RECEIVED
    assert claim.created_at.tzinfo is UTC
    assert claim.id != Claim(**claim_data()).id
