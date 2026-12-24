from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from claims_copilot.domain.models import Claim, WarningCode
from claims_copilot.domain.policies import Policy, policy_warnings


def make_policy(**overrides: Any) -> Policy:
    values: dict[str, Any] = {
        "policy_number": "POL-12345678",
        "form_code": "HO-DEMO",
        "insured_name": "Jordan Rivera",
        "coverage_limit": Decimal("100000"),
        "deductible": Decimal("1000"),
        "start_date": date(2026, 1, 1),
        "end_date": date(2027, 1, 1),
    }
    return Policy(**(values | overrides))


@pytest.mark.parametrize(
    ("day", "active"),
    [
        (date(2025, 12, 31), False),
        (date(2026, 1, 1), True),
        (date(2026, 12, 31), True),
        (date(2027, 1, 1), False),
    ],
)
def test_cover_starts_on_the_first_day_and_stops_on_the_end_day(day: date, active: bool) -> None:
    claim = Claim(policy_number="POL-12345678", loss_date=day)

    assert make_policy().active_on(day) is active
    codes = [warning.code for warning in policy_warnings(claim, make_policy())]
    assert codes == ([] if active else [WarningCode.POLICY_NOT_ACTIVE])


def test_unknown_policy_gets_a_warning() -> None:
    [warning] = policy_warnings(Claim(policy_number="POL-12345678"), None)

    assert warning.code == WarningCode.POLICY_NOT_FOUND


def test_nothing_is_said_about_details_that_are_not_known_yet() -> None:
    assert policy_warnings(Claim(), None) == []
    assert policy_warnings(Claim(policy_number="POL-12345678"), make_policy()) == []


@pytest.mark.parametrize(
    "wrong",
    [
        {"end_date": date(2026, 1, 1)},
        {"coverage_limit": Decimal("0")},
        {"deductible": Decimal("-1")},
        {"policy_number": "12345678"},
    ],
)
def test_impossible_policies_are_refused(wrong: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_policy(**wrong)


def test_a_policy_can_have_no_deductible() -> None:
    assert make_policy(deductible=Decimal("0")).model_dump(mode="json")["deductible"] == "0.00"
