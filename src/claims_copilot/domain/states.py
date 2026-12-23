"""Which claim status can follow which. PAID and REJECTED are final."""

from claims_copilot.domain.models import ClaimStatus, DecisionAction

ALLOWED_TRANSITIONS: dict[ClaimStatus, frozenset[ClaimStatus]] = {
    ClaimStatus.RECEIVED: frozenset({ClaimStatus.EXTRACTED, ClaimStatus.NEEDS_INFO}),
    ClaimStatus.EXTRACTED: frozenset({ClaimStatus.PROPOSED, ClaimStatus.NEEDS_INFO}),
    ClaimStatus.PROPOSED: frozenset(
        {ClaimStatus.PAID, ClaimStatus.REJECTED, ClaimStatus.NEEDS_INFO}
    ),
    ClaimStatus.NEEDS_INFO: frozenset({ClaimStatus.RECEIVED}),
    ClaimStatus.PAID: frozenset(),
    ClaimStatus.REJECTED: frozenset(),
}

STATUS_AFTER_DECISION: dict[DecisionAction, ClaimStatus] = {
    DecisionAction.APPROVE: ClaimStatus.PAID,
    DecisionAction.REJECT: ClaimStatus.REJECTED,
    DecisionAction.REQUEST_INFO: ClaimStatus.NEEDS_INFO,
}

DECISION_ONLY_STATUSES = frozenset({ClaimStatus.PAID, ClaimStatus.REJECTED})


class DecisionRequiredError(Exception):
    def __init__(self, new: ClaimStatus) -> None:
        super().__init__(f"A claim becomes {new} only through an adjuster's decision.")
        self.new = new


class InvalidTransitionError(Exception):
    def __init__(self, current: ClaimStatus, new: ClaimStatus) -> None:
        super().__init__(f"A claim cannot go from {current} to {new}.")
        self.current = current
        self.new = new


def check_transition(current: ClaimStatus, new: ClaimStatus) -> None:
    if new not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransitionError(current, new)
