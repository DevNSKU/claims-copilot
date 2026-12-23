import json
from collections import Counter
from datetime import date

import pytest
from generate_claims import MISSING, OUTPUT, SampleClaim, amount_in_words, generate, write_date

from claims_copilot.domain.models import ClaimCreate, PayeeCreate, PayeeRole
from claims_copilot.ingest.document import read_document

CLAIMS = generate()


def test_saved_files_match_the_generator() -> None:
    expected = {f"{claim.name}.txt": claim.email for claim in CLAIMS}
    expected |= {f"{claim.name}.json": claim.answers() for claim in CLAIMS}

    text_files = [path for path in OUTPUT.iterdir() if path.suffix != ".pdf"]
    saved = {path.name: path.read_text(encoding="utf-8") for path in text_files}

    assert saved == expected


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda claim: claim.name)
def test_pdf_has_the_same_words_as_the_email(claim: SampleClaim) -> None:
    text = read_document((OUTPUT / f"{claim.name}.pdf").read_bytes())

    assert text.split() == claim.email.split()


def test_there_are_40_different_claims() -> None:
    assert len({claim.email for claim in CLAIMS}) == 40


def test_two_claims_are_missing_each_field() -> None:
    missing = Counter(
        field for claim in CLAIMS for field, value in claim.truth.items() if value in (None, [])
    )
    assert missing == dict.fromkeys(MISSING, 2)


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda claim: claim.name)
def test_answers_fit_the_email(claim: SampleClaim) -> None:
    truth = claim.truth
    assert truth["claimant_name"] in claim.email
    if truth["policy_number"] is None:
        assert "POL-" not in claim.email
    else:
        assert truth["policy_number"] in claim.email
    assert (truth["reported_amount"] is None) == ("total cost" not in claim.email)
    assert (truth["payee_names"] == []) == ("payment" not in claim.email)
    for payee in truth["payee_names"][1:]:
        assert payee in claim.email


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda claim: claim.name)
def test_complete_answers_make_a_valid_claim(claim: SampleClaim) -> None:
    truth = json.loads(claim.answers())["truth"]
    if None in truth.values() or not truth["payee_names"]:
        pytest.skip("this claim has a missing field on purpose")

    names = truth.pop("payee_names")
    saved = ClaimCreate(
        **truth,
        description="Damage",
        payees=[PayeeCreate(name=names[0], role=PayeeRole.INSURED, share_percent="100")],
    )

    assert f"{saved.reported_amount:.2f}" == truth["reported_amount"]


@pytest.mark.parametrize(
    ("amount", "words"),
    [
        (800, "eight hundred"),
        (1000, "one thousand"),
        (12500, "twelve thousand five hundred"),
        (47900, "forty-seven thousand nine hundred"),
    ],
)
def test_amount_in_words(amount: int, words: str) -> None:
    assert amount_in_words(amount) == words


@pytest.mark.parametrize(
    ("style", "text"),
    [
        ("long", "on November 28, 2026"),
        ("iso", "on 2026-11-28"),
        ("us_numeric", "on 11/28/2026"),
        ("no_year", "on Nov 28"),
        ("days_ago", "three days ago"),
    ],
)
def test_write_date(style: str, text: str) -> None:
    assert write_date(date(2026, 11, 28), date(2026, 12, 1), style) == text
