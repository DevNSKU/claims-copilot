"""Measure how often the right policy clause is among the first five search results.

Free: it uses only the local database. uv run python scripts/score_search.py
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from claims_copilot.config import Settings
from claims_copilot.db.session import make_engine, make_session_factory
from claims_copilot.domain.policies import Clause
from claims_copilot.rag.embed import load_embedder
from claims_copilot.rag.search import PostgresClauseSearch

QUESTIONS = Path(__file__).parents[1] / "data" / "eval" / "questions.json"
FORM = "HO-DEMO"
TOP = 5

Search = Callable[[str], list[Clause]]


@dataclass(frozen=True)
class Question:
    question: str
    section_id: str
    split: str


def load_questions() -> list[Question]:
    return [Question(**item) for item in json.loads(QUESTIONS.read_text(encoding="utf-8"))]


def rank(clauses: list[Clause], section_id: str) -> int | None:
    numbers = [clause.section_id for clause in clauses]
    return numbers.index(section_id) + 1 if section_id in numbers else None


@dataclass(frozen=True)
class SearchScore:
    ranks: dict[str, int | None]

    @property
    def found(self) -> float:
        """Recall@5: the share of questions whose clause is in the first five."""
        return sum(place is not None for place in self.ranks.values()) / len(self.ranks)

    @property
    def mean_reciprocal_rank(self) -> float:
        return sum(1 / place for place in self.ranks.values() if place) / len(self.ranks)

    @property
    def missed(self) -> list[str]:
        return [question for question, place in self.ranks.items() if place is None]


def score(questions: list[Question], search: Search) -> SearchScore:
    return SearchScore(
        {item.question: rank(search(item.question), item.section_id) for item in questions}
    )


def report(name: str, questions: list[Question], search: Search) -> str:
    lines = [f"| {name} |"]
    for split in ("dev", "test"):
        result = score([item for item in questions if item.split == split], search)
        lines[0] += f" {result.found:.0%} | {result.mean_reciprocal_rank:.2f} |"
        lines += [f"  missed ({split}): {question}" for question in result.missed]
    return "\n".join(lines)


def main() -> None:
    settings = Settings()
    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    words = PostgresClauseSearch(sessions)
    print("| Search | dev recall@5 | dev MRR | test recall@5 | test MRR |")
    print("|---|---|---|---|---|")
    print(report("Words", load_questions(), lambda q: words.search(FORM, q, TOP)))
    embedder = load_embedder(settings.search_model)
    if embedder is not None:
        both = PostgresClauseSearch(sessions, embedder)
        print(report("Words and meaning", load_questions(), lambda q: both.search(FORM, q, TOP)))
    engine.dispose()


if __name__ == "__main__":
    main()
