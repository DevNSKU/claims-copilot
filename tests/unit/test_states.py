from itertools import product

import pytest

from claims_copilot.domain.models import ClaimStatus
from claims_copilot.domain.states import (
    ALLOWED_TRANSITIONS,
    InvalidTransitionError,
    check_transition,
)

S = ClaimStatus
EXPECTED = {
    (S.RECEIVED, S.EXTRACTED),
    (S.RECEIVED, S.NEEDS_INFO),
    (S.EXTRACTED, S.PROPOSED),
    (S.EXTRACTED, S.NEEDS_INFO),
    (S.PROPOSED, S.PAID),
    (S.PROPOSED, S.REJECTED),
    (S.PROPOSED, S.NEEDS_INFO),
    (S.PROPOSED, S.EXTRACTED),
    (S.NEEDS_INFO, S.EXTRACTED),
    (S.NEEDS_INFO, S.RECEIVED),
}


def test_every_status_has_a_rule() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(ClaimStatus)


@pytest.mark.parametrize(("current", "new"), list(product(ClaimStatus, ClaimStatus)))
def test_only_the_designed_transitions_are_allowed(current: ClaimStatus, new: ClaimStatus) -> None:
    if (current, new) in EXPECTED:
        check_transition(current, new)
    else:
        with pytest.raises(InvalidTransitionError):
            check_transition(current, new)


def test_error_message_names_both_statuses() -> None:
    with pytest.raises(InvalidTransitionError, match="from RECEIVED to PAID"):
        check_transition(S.RECEIVED, S.PAID)
