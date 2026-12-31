"""Let an AI read the sample emails and mark its answers.

A local model is free: uv run python scripts/score_extraction.py --provider ollama --count 3
Claude is paid: use --provider claude, or --provider bedrock
"""

import argparse
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from generate_claims import COUNT, SampleClaim, generate

from claims_copilot.config import Settings
from claims_copilot.domain.models import ClaimStatus
from claims_copilot.ingest.extract import ExtractionResult, extract_claim
from claims_copilot.llm.base import LLMError, LLMProvider
from claims_copilot.llm.choose import choose_provider
from claims_copilot.llm.record import cost_usd
from claims_copilot.web.admin import reader_name

FIELDS = ["policy_number", "claimant_name", "loss_date", "reported_amount", "payee_names"]
WORKERS = 4


@dataclass(frozen=True)
class Score:
    claim: SampleClaim
    result: ExtractionResult
    answers: dict[str, Any]

    @property
    def wrong(self) -> list[str]:
        return [name for name in FIELDS if self.answers.get(name) != expected(self.claim, name)]


def expected(claim: SampleClaim, name: str) -> Any:
    value = claim.truth[name]
    return sorted(value) if name == "payee_names" else value


def answers(result: ExtractionResult) -> dict[str, Any]:
    found = result.extraction
    if found is None:
        return {}
    loss_date, amount = found.loss_date.value, found.reported_amount.value
    return {
        "policy_number": found.policy_number.value,
        "claimant_name": found.claimant_name.value,
        "loss_date": None if loss_date is None else loss_date.isoformat(),
        "reported_amount": None if amount is None else f"{amount:.2f}",
        "payee_names": sorted(payee.value for payee in found.payee_names if payee.value),
    }


def score(claim: SampleClaim, provider: LLMProvider, today: date) -> Score:
    result = extract_claim(claim.email, provider, today)
    return Score(claim, result, answers(result))


def score_all(claims: list[SampleClaim], provider: LLMProvider, today: date) -> list[Score]:
    """Score one claim alone first, so a sign-in or credit problem stops the run early."""
    first = score(claims[0], provider, today)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return [first, *pool.map(lambda claim: score(claim, provider, today), claims[1:])]


def percent(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.1f}%)"


def cost(scores: Iterable[Score]) -> Decimal | None:
    costs = [
        cost_usd(reply.model, reply.input_tokens, reply.output_tokens)
        for item in scores
        for reply in item.result.replies
    ]
    known = [item for item in costs if item is not None]
    return sum(known, Decimal(0)) if len(known) == len(costs) else None


def report(name: str, scores: list[Score], today: date) -> str:
    total = len(scores)
    right = sum(len(FIELDS) - len(item.wrong) for item in scores)
    unnoticed = [
        item for item in scores if item.wrong and item.result.status == ClaimStatus.EXTRACTED
    ]
    dollars = cost(scores)
    lines = [
        "# Extraction score",
        "",
        f"- Answered by: {name}",
        f"- Date: {today.isoformat()}",
        f"- Emails: {total}, synthetic and written from one template",
        f"- Details right: {percent(right, total * len(FIELDS))}",
        f"- Wrong but passed every check: {percent(len(unnoticed), total)}",
        f"- Needed a second try: {percent(sum(len(s.result.replies) > 1 for s in scores), total)}",
        f"- Cost: {'unknown' if dollars is None else f'${dollars:.4f}'}",
        "",
        "| Detail | Right |",
        "|---|---|",
    ]
    for name in FIELDS:
        lines.append(f"| {name} | {percent(sum(name not in s.wrong for s in scores), total)} |")
    mistakes = [
        f"- {item.claim.name} {name}: expected {expected(item.claim, name)}, "
        f"got {item.answers.get(name)}"
        for item in scores
        for name in item.wrong
    ]
    return "\n".join([*lines, "", "## Mistakes", "", *(mistakes or ["None"]), ""])


def main() -> None:
    parser = argparse.ArgumentParser(description="Score how well an AI reads the sample emails.")
    parser.add_argument("--count", type=int, default=3, choices=range(1, COUNT + 1), metavar="N")
    parser.add_argument("--provider", choices=["ollama", "claude", "bedrock"], required=True)
    options = parser.parse_args()
    settings = Settings(llm_provider=options.provider)
    today = date.today()
    try:
        provider = choose_provider(settings)
        scores = score_all(generate()[: options.count], provider, today)
    except LLMError as error:
        sys.exit(f"The AI could not be used: {error}")
    print(report(reader_name(settings), scores, today))


if __name__ == "__main__":
    main()
