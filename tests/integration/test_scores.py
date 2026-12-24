"""The free scores must not get worse. They measure the search and the demo rules, not Claude."""

import os
from pathlib import Path

import pytest
from score_outcomes import answer, load_cases
from score_search import FORM, TOP, load_questions, score
from sqlalchemy import Engine

from claims_copilot.db.session import make_session_factory
from claims_copilot.llm.demo import DemoProvider
from claims_copilot.rag.embed import Embedder, load_embedder
from claims_copilot.rag.search import PostgresClauseSearch
from claims_copilot.seed import add_policies

MODEL = Path(__file__).parents[2] / "models" / "bge-small-en-v1.5"


@pytest.fixture
def embedder() -> Embedder:
    found = load_embedder(MODEL)
    if found is None:
        if os.environ.get("CI"):
            pytest.fail("The search model is missing.")
        pytest.skip("Run: uv run python scripts/download_model.py")
    return found


def test_search_by_meaning_reaches_the_goal(engine: Engine, embedder: Embedder) -> None:
    sessions = make_session_factory(engine)
    add_policies(sessions, embedder)
    search = PostgresClauseSearch(sessions, embedder)

    found = score(load_questions(), lambda question: search.search(FORM, question, TOP))

    assert found.found >= 0.9
    truck = search.search(FORM, "A truck backed into the porch", TOP)
    assert "III.H" in [clause.section_id for clause in truck]
    assert search.search(FORM, "  ", TOP) == []


def test_clauses_saved_before_get_their_vectors(engine: Engine, embedder: Embedder) -> None:
    sessions = make_session_factory(engine)
    add_policies(sessions)
    search = PostgresClauseSearch(sessions, embedder)

    assert search.add_embeddings() == 32
    assert search.add_embeddings() == 0


def test_scores_stay_above_their_floor(engine: Engine) -> None:
    sessions = make_session_factory(engine)
    add_policies(sessions)
    search = PostgresClauseSearch(sessions)

    found = score(load_questions(), lambda question: search.search(FORM, question, TOP))
    answers = [answer(case, search, DemoProvider()) for case in load_cases()]

    assert found.found >= 0.75
    assert sum(item.is_right for item in answers) / len(answers) >= 0.5
    assert all(not item.result.dropped_quotes for item in answers)
