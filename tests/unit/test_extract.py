from datetime import date
from typing import Any

import pytest
from generate_claims import SampleClaim, generate

from claims_copilot.domain.models import ClaimStatus
from claims_copilot.ingest.extract import RECORD_CLAIM, extract_claim
from claims_copilot.llm.base import Reply
from claims_copilot.llm.fake import FakeProvider

TODAY = date(2026, 12, 23)
CLAIMS = generate()

EMAIL = """\
From: jordan.rivera@example.com
Date: 2026-12-04

My policy number is POL-12345678. A pipe burst and flooded the
kitchen three days ago. The total cost is $12,500.00. Please pay me and Example Bank.

Jordan Rivera
"""


def found(value: str | None, evidence: str | None) -> dict[str, Any]:
    return {"value": value, "evidence": evidence}


def answer(**changes: Any) -> dict[str, Any]:
    return {
        "policy_number": found("POL-12345678", "POL-12345678"),
        "claimant_name": found("Jordan Rivera", "Jordan Rivera"),
        "loss_date": found("2026-12-01", "three days ago"),
        "reported_amount": found("12500.00", "The total cost is $12,500.00"),
        "description": found("A pipe burst.", "A pipe burst and flooded the kitchen"),
        "payee_names": [
            found("Jordan Rivera", "Please pay me and Example Bank"),
            found("Example Bank", "Please pay me and Example Bank"),
        ],
    } | changes


def test_good_answer_is_accepted_first_time() -> None:
    provider = FakeProvider([Reply(answer())])

    result = extract_claim(EMAIL, provider, TODAY)

    assert result.status == ClaimStatus.EXTRACTED
    assert result.extraction is not None
    assert result.extraction.loss_date.value == date(2026, 12, 1)
    assert len(provider.prompts) == 1
    assert EMAIL in provider.prompts[0]


def test_me_becomes_the_claimant_who_signed_the_letter() -> None:
    quote = "Please pay me and Example Bank"
    provider = FakeProvider(
        [Reply(answer(payee_names=[found("Me", quote), found("Example Bank", quote)]))]
    )

    result = extract_claim(EMAIL, provider, TODAY)

    assert result.status == ClaimStatus.EXTRACTED
    assert result.extraction is not None
    payees = [(payee.value, payee.evidence) for payee in result.extraction.payee_names]
    assert payees == [("Jordan Rivera", quote), ("Example Bank", quote)]
    assert len(provider.prompts) == 1


@pytest.mark.parametrize("signature", ["Sam Lee, for Jordan Rivera", "Sam Lee", "Sent by phone"])
def test_me_is_not_replaced_if_the_claimant_did_not_sign(signature: str) -> None:
    letter = EMAIL.replace("\nJordan Rivera\n", f"\nThe claim is for Jordan Rivera.\n{signature}\n")
    me = answer(payee_names=[found("me", "Please pay me and Example Bank")])

    result = extract_claim(letter, FakeProvider([Reply(me), Reply(me)]), TODAY)

    assert result.status == ClaimStatus.NEEDS_INFO
    assert result.problems == ["payee_names.0: write the name of the person, not 'me'"]


BAD_ANSWERS: dict[str, tuple[dict[str, Any] | None, str]] = {
    "form not used": (None, "record_claim was not called"),
    "unknown field": (answer(mood="angry"), "mood: Extra inputs are not permitted"),
    "not a date": (answer(loss_date=found("soon", "three days ago")), "loss_date.value: "),
    "made-up evidence": (
        answer(policy_number=found("POL-99999999", "policy POL-99999999")),
        "policy_number: the evidence is not in the document",
    ),
    "no evidence": (
        answer(claimant_name=found("Jordan Rivera", None)),
        "claimant_name: evidence is missing",
    ),
    "made-up payee": (
        answer(payee_names=[found("Mallory", "Please pay Mallory")]),
        "payee_names.0: the evidence is not in the document",
    ),
    "us instead of a name": (
        answer(payee_names=[found("us", "Please pay me and Example Bank")]),
        "payee_names.0: write the name of the person, not 'us'",
    ),
    "made-up name with a real quote": (
        answer(claimant_name=found("Jordan Smith", "Jordan Rivera")),
        "claimant_name: this name is not in the document",
    ),
    "wrong policy number": (
        answer(policy_number=found("12345678", "POL-12345678")),
        "policy_number: must be POL- followed by 8 digits",
    ),
    "negative amount": (
        answer(reported_amount=found("-5", "$12,500.00")),
        "reported_amount: must be above 0 with at most 2 decimals",
    ),
    "future date": (
        answer(loss_date=found("2027-01-01", "three days ago")),
        "loss_date: cannot be in the future",
    ),
    "empty text": (
        answer(description=found("", "A pipe burst")),
        "description: must not be empty",
    ),
}


@pytest.mark.parametrize("case", BAD_ANSWERS)
def test_bad_answer_is_sent_back_once_with_the_problem(case: str) -> None:
    bad, problem = BAD_ANSWERS[case]
    provider = FakeProvider([Reply(bad), Reply(answer())])

    result = extract_claim(EMAIL, provider, TODAY)

    assert result.status == ClaimStatus.EXTRACTED
    assert problem not in provider.prompts[0]
    assert problem in provider.prompts[1]
    assert EMAIL in provider.prompts[1]


@pytest.mark.parametrize("case", BAD_ANSWERS)
def test_two_bad_answers_need_a_person(case: str) -> None:
    bad, problem = BAD_ANSWERS[case]
    provider = FakeProvider([Reply(bad), Reply(bad)])

    result = extract_claim(EMAIL, provider, TODAY)

    assert result.status == ClaimStatus.NEEDS_INFO
    assert any(problem in found_problem for found_problem in result.problems)
    assert len(provider.prompts) == 2


def test_missing_detail_is_reported_without_asking_again() -> None:
    provider = FakeProvider([Reply(answer(policy_number=found(None, None), payee_names=[]))])

    result = extract_claim(EMAIL, provider, TODAY)

    assert result.status == ClaimStatus.NEEDS_INFO
    assert result.missing == ["policy_number", "payee_names"]
    assert result.problems == []


def test_form_has_every_detail_and_explains_it() -> None:
    properties = RECORD_CLAIM.input_schema["properties"]

    assert set(properties) == set(answer())
    assert all(field["description"] for field in properties.values())


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda claim: claim.name)
def test_correct_answers_to_the_sample_emails_pass_every_check(claim: SampleClaim) -> None:
    body = claim.email.splitlines()[7]

    def field(name: str, evidence: str) -> dict[str, Any]:
        value = claim.truth[name]
        return found(value, evidence if value else None)

    truth = {
        "policy_number": field("policy_number", claim.email),
        "claimant_name": field("claimant_name", claim.truth["claimant_name"]),
        "loss_date": field("loss_date", body),
        "reported_amount": field("reported_amount", body),
        "description": found("Damage to the house.", body),
        "payee_names": [found(name, body) for name in claim.truth["payee_names"]],
    }

    result = extract_claim(claim.email, FakeProvider([Reply(truth)]), TODAY)

    expected_missing = [name for name, value in claim.truth.items() if not value]
    assert result.problems == []
    assert result.missing == expected_missing
    assert result.status == (ClaimStatus.NEEDS_INFO if expected_missing else ClaimStatus.EXTRACTED)
