from datetime import date
from decimal import Decimal
from typing import Any

from generate_claims import SampleClaim, generate
from score_extraction import FIELDS, cost, report, score, score_all

from claims_copilot.llm.base import Reply
from claims_copilot.llm.fake import FakeProvider

TODAY = date(2026, 12, 23)
CLAIM = generate()[1]


def reply(claim: SampleClaim, **changes: Any) -> Reply:
    body = claim.email.splitlines()[7]
    values = claim.truth | {"description": "Damage."} | changes
    evidence = {name: values[name] for name in ("policy_number", "claimant_name")}
    answer: dict[str, Any] = {
        name: {"value": value, "evidence": evidence.get(name, body)}
        for name, value in values.items()
    }
    answer["payee_names"] = [{"value": name, "evidence": body} for name in values["payee_names"]]
    return Reply(answer, input_tokens=1000, output_tokens=100, model="claude-opus-5-6")


def test_right_answers_get_full_marks_in_any_payee_order() -> None:
    names = list(reversed(CLAIM.truth["payee_names"]))

    result = score(CLAIM, FakeProvider([reply(CLAIM, payee_names=names)]), TODAY)

    assert result.wrong == []


def test_wrong_amount_that_passes_the_checks_is_reported() -> None:
    result = score(CLAIM, FakeProvider([reply(CLAIM, reported_amount="500")]), TODAY)

    text = report("claude-opus-5-6", [result], TODAY)

    assert result.wrong == ["reported_amount"]
    assert "Details right: 4/5 (80.0%)" in text
    assert "Wrong but passed every check: 1/1 (100.0%)" in text
    assert f"- {CLAIM.name} reported_amount: expected 42100.00, got 500.00" in text


def test_no_usable_answer_gets_no_marks() -> None:
    result = score(CLAIM, FakeProvider([Reply(None), Reply(None)]), TODAY)

    assert result.wrong == FIELDS
    assert "Needed a second try: 1/1" in report("claude-opus-5-6", [result], TODAY)


def test_cost_counts_every_try() -> None:
    first_try = Reply(None, input_tokens=1000, output_tokens=100, model="claude-opus-5-6")
    result = score(CLAIM, FakeProvider([first_try, reply(CLAIM)]), TODAY)

    assert cost([result]) == Decimal("0.012")


def test_cost_is_unknown_without_a_price() -> None:
    result = score(CLAIM, FakeProvider([Reply(None, model="new-model"), Reply(None)]), TODAY)

    assert cost([result]) is None


def test_scores_keep_the_order_of_the_claims() -> None:
    claims = [CLAIM] * 6

    scores = score_all(claims, FakeProvider([reply(CLAIM) for _ in claims]), TODAY)

    assert [item.claim for item in scores] == claims
