from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from time import sleep
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from claims_copilot.db import repositories
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.domain.models import (
    ActorKind,
    Claim,
    ClaimStatus,
    DecisionAction,
    DecisionRequest,
)
from claims_copilot.domain.states import InvalidTransitionError, check_transition

from .factories import make_claim

APPROVE = DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("10000.01"))
REJECT = DecisionRequest(action=DecisionAction.REJECT, reason="Flood is not covered")
REQUEST_INFO = DecisionRequest(action=DecisionAction.REQUEST_INFO, reason="Send the invoice")


def new_key() -> str:
    return str(uuid4())


def fetch(engine: Engine, sql: str) -> list[tuple[Any, ...]]:
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(sql))]


def test_approve_saves_decision_payments_status_and_history(
    repository: PostgresClaimRepository, engine: Engine, proposed: Claim, adjuster_id: UUID
) -> None:
    result = repository.decide(proposed.id, APPROVE, adjuster_id, new_key())

    assert result is not None
    assert repository.get(proposed.id) == result.claim
    assert result.claim.status == ClaimStatus.PAID
    assert fetch(engine, "SELECT id, action, decided_by, split FROM decisions") == [
        (
            result.decision.id,
            "approve",
            adjuster_id,
            [
                {"name": "Jordan Rivera", "role": "insured", "share_percent": "66.67"},
                {"name": "First Bank", "role": "mortgagee", "share_percent": "33.33"},
            ],
        )
    ]
    assert fetch(
        engine,
        "SELECT p.name, m.amount, m.currency, m.status FROM payments m"
        " JOIN payees p ON p.id = m.payee_id ORDER BY p.position",
    ) == [
        ("Jordan Rivera", Decimal("6667.01"), "USD", "created"),
        ("First Bank", Decimal("3333.00"), "USD", "created"),
    ]
    event = repository.history(proposed.id)[-1]
    assert (event.actor_kind, event.actor_user_id, event.action) == (
        ActorKind.USER,
        adjuster_id,
        "decision_approved",
    )
    assert event.after == {"status": "PAID", "decision_id": str(result.decision.id)}


@pytest.mark.parametrize(
    ("request_", "status"),
    [(REJECT, ClaimStatus.REJECTED), (REQUEST_INFO, ClaimStatus.NEEDS_INFO)],
)
def test_other_decisions_create_no_payment(
    repository: PostgresClaimRepository,
    engine: Engine,
    proposed: Claim,
    adjuster_id: UUID,
    request_: DecisionRequest,
    status: ClaimStatus,
) -> None:
    result = repository.decide(proposed.id, request_, adjuster_id, new_key())

    assert result is not None
    assert result.claim.status == status
    assert result.payments == []
    assert fetch(engine, "SELECT reason FROM decisions") == [(request_.reason,)]
    assert fetch(engine, "SELECT id FROM payments") == []


def test_payee_whose_share_is_under_a_cent_gets_no_payment(
    repository: PostgresClaimRepository, engine: Engine, proposed: Claim, adjuster_id: UUID
) -> None:
    one_cent = DecisionRequest(action=DecisionAction.APPROVE, payable=Decimal("0.01"))

    repository.decide(proposed.id, one_cent, adjuster_id, new_key())

    assert fetch(engine, "SELECT amount FROM payments") == [(Decimal("0.01"),)]


@pytest.mark.parametrize("request_", [APPROVE, REJECT, REQUEST_INFO])
def test_claim_that_is_not_proposed_cannot_be_decided(
    repository: PostgresClaimRepository,
    engine: Engine,
    adjuster_id: UUID,
    request_: DecisionRequest,
) -> None:
    claim = repository.add(make_claim())

    with pytest.raises(InvalidTransitionError):
        repository.decide(claim.id, request_, adjuster_id, new_key())

    assert repository.get(claim.id) == claim
    assert fetch(engine, "SELECT id FROM decisions") == []


def test_unknown_claim_returns_none(repository: PostgresClaimRepository, adjuster_id: UUID) -> None:
    assert repository.decide(uuid4(), APPROVE, adjuster_id, new_key()) is None


def test_unknown_adjuster_is_refused(
    repository: PostgresClaimRepository, engine: Engine, proposed: Claim
) -> None:
    with pytest.raises(IntegrityError, match="fk_decisions_decided_by_users"):
        repository.decide(proposed.id, APPROVE, uuid4(), new_key())

    assert fetch(engine, "SELECT status FROM claims") == [("PROPOSED",)]


def test_nothing_is_saved_when_the_last_write_fails(
    repository: PostgresClaimRepository, engine: Engine, proposed: Claim, adjuster_id: UUID
) -> None:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events RENAME TO audit_events_hidden"))
    try:
        with pytest.raises(DBAPIError):
            repository.decide(proposed.id, APPROVE, adjuster_id, new_key())
    finally:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events_hidden RENAME TO audit_events"))

    assert fetch(engine, "SELECT status FROM claims") == [("PROPOSED",)]
    assert fetch(engine, "SELECT id FROM decisions") == []
    assert fetch(engine, "SELECT id FROM payments") == []


@pytest.fixture
def decide_at_once(
    repository: PostgresClaimRepository,
    proposed: Claim,
    adjuster_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[list[DecisionRequest]], list[bool]]:
    def slow_check(current: ClaimStatus, new: ClaimStatus) -> None:
        check_transition(current, new)
        sleep(0.2)

    monkeypatch.setattr(repositories, "check_transition", slow_check)

    def run(requests: list[DecisionRequest]) -> list[bool]:
        barrier = Barrier(len(requests))

        def decide(request: DecisionRequest) -> bool:
            barrier.wait()
            try:
                repository.decide(proposed.id, request, adjuster_id, new_key())
            except InvalidTransitionError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            return list(pool.map(decide, requests))

    return run


def test_ten_approvals_at_once_pay_only_once(
    engine: Engine, decide_at_once: Callable[[list[DecisionRequest]], list[bool]]
) -> None:
    results = decide_at_once([APPROVE] * 10)

    assert results.count(True) == 1
    assert fetch(engine, "SELECT count(*) FROM decisions") == [(1,)]
    assert fetch(engine, "SELECT count(*), sum(amount) FROM payments") == [(2, APPROVE.payable)]


def test_approve_and_reject_at_once_only_one_wins(
    engine: Engine, decide_at_once: Callable[[list[DecisionRequest]], list[bool]]
) -> None:
    results = decide_at_once([APPROVE, REJECT])

    assert results.count(True) == 1
    [(action, status)] = fetch(
        engine, "SELECT d.action, c.status FROM decisions d JOIN claims c ON c.id = d.claim_id"
    )
    assert (action, status) in {("approve", "PAID"), ("reject", "REJECTED")}
    assert fetch(engine, "SELECT count(*) FROM payments") == [(2 if action == "approve" else 0,)]


INSERT_DECISION = (
    "INSERT INTO decisions (id, claim_id, action, reason, split, decided_by)"
    " SELECT gen_random_uuid(), claim_id, {action}, {reason}, {split}, decided_by FROM decisions"
)
INSERT_PAYMENT = (
    "INSERT INTO payments"
    " (id, decision_id, decision_action, payee_id, amount, currency, status)"
    " SELECT gen_random_uuid(), {decision}, {action}, p.id, {amount}, 'USD', 'created'"
    " FROM decisions d JOIN payees p ON p.claim_id = d.claim_id"
)


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        (
            INSERT_DECISION.format(action="'approve'", reason="NULL", split="'[]'"),
            "one_final_decision",
        ),
        (
            INSERT_DECISION.format(action="'reject'", reason="'Changed my mind'", split="NULL"),
            "one_final_decision",
        ),
        (
            INSERT_DECISION.format(action="'request_info'", reason="NULL", split="NULL"),
            "ck_decisions_reason_required",
        ),
        (
            INSERT_DECISION.format(action="'request_info'", reason="' '", split="NULL"),
            "ck_decisions_reason_required",
        ),
        (
            INSERT_DECISION.format(action="'request_info'", reason="'Why?'", split="'[]'"),
            "ck_decisions_split_only_on_approve",
        ),
        (
            INSERT_PAYMENT.format(decision="d.id", action="'approve'", amount="5"),
            "uq_payments_decision_id_payee_id",
        ),
        (
            INSERT_PAYMENT.format(decision="gen_random_uuid()", action="'approve'", amount="5"),
            "fk_payments_decision_id_decisions",
        ),
        (
            INSERT_PAYMENT.format(decision="d.id", action="'approve'", amount="0"),
            "ck_payments_amount_positive",
        ),
    ],
)
def test_database_refuses_bad_rows_after_an_approval(
    repository: PostgresClaimRepository,
    engine: Engine,
    proposed: Claim,
    adjuster_id: UUID,
    sql: str,
    constraint: str,
) -> None:
    repository.decide(proposed.id, APPROVE, adjuster_id, new_key())

    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(text(sql))


@pytest.mark.parametrize(
    ("claimed_action", "constraint"),
    [
        ("'reject'", "ck_payments_approved_only"),
        ("'approve'", "fk_payments_decision_id_decisions"),
    ],
)
def test_database_refuses_a_payment_for_a_rejected_claim(
    repository: PostgresClaimRepository,
    engine: Engine,
    proposed: Claim,
    adjuster_id: UUID,
    claimed_action: str,
    constraint: str,
) -> None:
    repository.decide(proposed.id, REJECT, adjuster_id, new_key())
    sql = INSERT_PAYMENT.format(decision="d.id", action=claimed_action, amount="5")

    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(text(sql))
