"""Compare suggested outcomes with hand-written answers.

The demo rules are free: uv run python scripts/score_outcomes.py
Claude is paid: uv run python scripts/score_outcomes.py --provider claude --count 3
"""

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from claims_copilot.assess.coverage import CoverageResult, ask_about_coverage
from claims_copilot.assess.propose import clauses_for
from claims_copilot.config import Settings
from claims_copilot.db.session import make_engine, make_session_factory
from claims_copilot.domain.models import Claim
from claims_copilot.domain.proposals import Outcome
from claims_copilot.llm.base import LLMError, LLMProvider
from claims_copilot.llm.claude import ClaudeProvider
from claims_copilot.llm.demo import DemoProvider
from claims_copilot.llm.record import cost_usd
from claims_copilot.rag.embed import load_embedder
from claims_copilot.rag.search import ClauseSearch, PostgresClauseSearch

CASES = Path(__file__).parents[1] / "data" / "eval" / "outcomes.json"
FORM = "HO-DEMO"


@dataclass(frozen=True)
class Case:
    claim: str
    outcome: Outcome
    section_id: str | None


@dataclass(frozen=True)
class Answer:
    case: Case
    result: CoverageResult

    @property
    def is_right(self) -> bool:
        return self.result.outcome == self.case.outcome

    @property
    def is_wrong_approval(self) -> bool:
        """The most costly mistake: money suggested for a loss that is not covered."""
        return self.result.outcome == Outcome.APPROVE and not self.is_right

    @property
    def cites_the_clause(self) -> bool:
        return self.case.section_id in {item.section_id for item in self.result.citations}


def load_cases() -> list[Case]:
    items = json.loads(CASES.read_text(encoding="utf-8"))
    return [Case(item["claim"], Outcome(item["outcome"]), item["section_id"]) for item in items]


def answer(case: Case, search: ClauseSearch, provider: LLMProvider) -> Answer:
    claim = Claim(description=case.claim, loss_date=date(2026, 12, 1))
    return Answer(case, ask_about_coverage(claim, clauses_for(claim, FORM, search), provider))


def percent(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)"


def report(name: str, answers: list[Answer]) -> str:
    with_clause = [item for item in answers if item.case.section_id]
    replies = [reply for item in answers for reply in item.result.replies]
    costs = [cost_usd(reply.model, reply.input_tokens, reply.output_tokens) for reply in replies]
    known = [item for item in costs if item is not None]
    dollars = f"${sum(known, Decimal(0)):.4f}" if len(known) == len(costs) else "unknown"
    lines = [
        "# Outcome score",
        "",
        f"- Answered by: {name}",
        f"- Right outcome: {percent(sum(item.is_right for item in answers), len(answers))}",
        f"- Wrong approvals: {sum(item.is_wrong_approval for item in answers)}",
        f"- Expected clause quoted: "
        f"{percent(sum(item.cites_the_clause for item in with_clause), len(with_clause))}",
        f"- Quotes removed: {sum(item.result.dropped_quotes for item in answers)}",
        f"- Cost: {dollars}",
        "",
        "## Mistakes",
        "",
    ]
    mistakes = [
        f"- {item.case.claim} Expected {item.case.outcome}, got {item.result.outcome}."
        for item in answers
        if not item.is_right
    ]
    return "\n".join([*lines, *(mistakes or ["None"])])


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the suggested outcomes.")
    parser.add_argument("--provider", choices=["demo", "claude"], default="demo")
    parser.add_argument("--count", type=int, default=None, help="Only the first cases.")
    options = parser.parse_args()
    settings = Settings()
    engine = make_engine(settings.database_url)
    search = PostgresClauseSearch(
        make_session_factory(engine), load_embedder(settings.search_model)
    )
    try:
        provider: LLMProvider = DemoProvider()
        name = "demo rules, not AI"
        if options.provider == "claude":
            provider, name = ClaudeProvider(settings.claude_model), settings.claude_model
        answers = [answer(case, search, provider) for case in load_cases()[: options.count]]
    except LLMError as error:
        sys.exit(f"Claude could not be used: {error}")
    finally:
        engine.dispose()
    print(report(name, answers))


if __name__ == "__main__":
    main()
