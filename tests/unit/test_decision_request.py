from decimal import Decimal

import pytest
from pydantic import ValidationError

from claims_copilot.domain.models import DecisionAction, DecisionRequest


@pytest.mark.parametrize(
    "values",
    [
        {"action": "approve"},
        {"action": "approve", "payable": "0"},
        {"action": "reject"},
        {"action": "reject", "reason": "   "},
        {"action": "reject", "reason": "Not covered", "payable": "10.00"},
        {"action": "request_info"},
    ],
)
def test_incomplete_decisions_are_refused(values: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        DecisionRequest.model_validate(values)


def test_complete_decisions_are_accepted() -> None:
    DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("10.00"))
    DecisionRequest(action=DecisionAction.REJECT, reason="Not covered")
    DecisionRequest(action=DecisionAction.REQUEST_INFO, reason="Send the plumber's invoice")
