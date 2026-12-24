import pytest
from sqlalchemy import Engine

from claims_copilot.db.policies import PostgresPolicyRepository
from claims_copilot.db.session import make_session_factory
from claims_copilot.domain.policies import ClauseKind, PolicyForm
from claims_copilot.rag.chunking import split_form
from claims_copilot.rag.search import PostgresClauseSearch
from claims_copilot.seed import add_policies

FORM = "HO-DEMO"


@pytest.fixture
def search(engine: Engine) -> PostgresClauseSearch:
    sessions = make_session_factory(engine)
    add_policies(sessions)
    return PostgresClauseSearch(sessions)


def test_burst_pipe_finds_the_water_clause(search: PostgresClauseSearch) -> None:
    found = search.search(FORM, "A pipe burst and water ruined the kitchen", limit=5)

    assert found[0].section_id == "III.A"
    assert len(found) == 5
    scores = [clause.score or 0 for clause in found]
    assert scores == sorted(scores, reverse=True)


def test_search_can_look_only_at_exclusions(search: PostgresClauseSearch) -> None:
    found = search.search(FORM, "water leaks for years", limit=3, kinds=[ClauseKind.EXCLUSION])

    assert found[0].section_id == "V.B"
    assert {clause.kind for clause in found} == {ClauseKind.EXCLUSION}


@pytest.mark.parametrize("question", ["", "the and of", "zzzz", "a & b | !c :* '"])
def test_odd_questions_find_nothing(search: PostgresClauseSearch, question: str) -> None:
    assert search.search(FORM, question, limit=5) == []


def test_clauses_come_only_from_the_form_asked_for(
    engine: Engine, search: PostgresClauseSearch
) -> None:
    other = PolicyForm(code="OTHER", title="Other", licence="MIT")
    PostgresPolicyRepository(make_session_factory(engine)).add_missing(other, [])
    search.add_form(
        "OTHER", split_form("\n## I. X\n\n### I.A [coverage] Pipes\nA pipe that burst.")
    )

    [found] = search.search("OTHER", "burst pipe", limit=20)

    assert found.text == "A pipe that burst."
    assert found.id not in {clause.id for clause in search.search(FORM, "burst pipe", limit=20)}
    assert search.of_kind("OTHER", [ClauseKind.LIMIT]) == []


def test_loading_a_form_again_adds_nothing(engine: Engine, search: PostgresClauseSearch) -> None:
    clauses = split_form("\n## I. Definitions\n\n### I.A [definition] Dwelling\nChanged.")

    assert search.add_form(FORM, clauses) == 0
    assert search.form_exists(FORM)
    assert not search.form_exists("NONE")
