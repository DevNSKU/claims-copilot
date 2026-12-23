from datetime import date
from pathlib import Path

import pytest
from generate_claims import SampleClaim, generate
from pydantic import ValidationError

from claims_copilot.config import Settings
from claims_copilot.domain.models import ClaimStatus
from claims_copilot.ingest.document import read_document
from claims_copilot.ingest.extract import extract_claim
from claims_copilot.llm.choose import choose_provider
from claims_copilot.llm.claude import ClaudeProvider
from claims_copilot.llm.demo import DemoProvider

CLAIMS = generate()
PDFS = Path(__file__).parents[2] / "data" / "claims"
TODAY = date(2026, 12, 23)
UNREADABLE = {"date_no_year", "date_days_ago", "amount_words"}


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda claim: claim.name)
def test_demo_reader_is_right_or_leaves_it_out(claim: SampleClaim) -> None:
    result = extract_claim(claim.email, DemoProvider(), TODAY)

    assert result.problems == []
    assert result.extraction is not None
    read = result.extraction.model_dump(mode="json")
    for name in ("policy_number", "claimant_name", "loss_date", "reported_amount"):
        value = read[name]["value"]
        if value is not None:
            assert value.removesuffix(".00") == claim.truth[name].removesuffix(".00")
    assert [payee["value"] for payee in read["payee_names"]] == claim.truth["payee_names"]
    hard = UNREADABLE & set(claim.traits) or any(t.startswith("missing_") for t in claim.traits)
    assert result.status == (ClaimStatus.NEEDS_INFO if hard else ClaimStatus.EXTRACTED)


def test_demo_reader_gives_the_same_answer_for_pdfs() -> None:
    for claim in CLAIMS:
        text = read_document((PDFS / f"{claim.name}.pdf").read_bytes())
        from_pdf = extract_claim(text, DemoProvider(), TODAY)
        assert from_pdf == extract_claim(claim.email, DemoProvider(), TODAY)


@pytest.mark.parametrize(
    "letter",
    [
        "A pipe burst.",
        "Hello, it broke on 2026-13-45. Please make the payment to me.",
        "",
    ],
)
def test_unknown_letter_is_left_for_a_person(letter: str) -> None:
    result = extract_claim(letter, DemoProvider(), TODAY)

    assert result.status == ClaimStatus.NEEDS_INFO
    assert result.problems == []
    assert "loss_date" in result.missing


def test_the_setting_chooses_who_reads() -> None:
    assert isinstance(choose_provider(Settings(llm_provider="demo")), DemoProvider)
    assert isinstance(choose_provider(Settings(llm_provider="claude")), ClaudeProvider)


def test_demo_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)

    assert Settings(_env_file=None).llm_provider == "demo"


def test_unknown_reader_stops_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "cluade")

    with pytest.raises(ValidationError, match="llm_provider"):
        Settings()
