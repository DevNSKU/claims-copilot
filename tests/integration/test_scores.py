"""The free scores must not get worse. They measure the search and the demo rules, not Claude."""

from score_outcomes import answer, load_cases
from score_search import FORM, TOP, load_questions, score
from sqlalchemy import Engine

from claims_copilot.db.session import make_session_factory
from claims_copilot.llm.demo import DemoProvider
from claims_copilot.rag.search import PostgresClauseSearch
from claims_copilot.seed import add_policies


def test_scores_stay_above_their_floor(engine: Engine) -> None:
    sessions = make_session_factory(engine)
    add_policies(sessions)
    search = PostgresClauseSearch(sessions)

    found = score(load_questions(), lambda question: search.search(FORM, question, TOP))
    answers = [answer(case, search, DemoProvider()) for case in load_cases()]

    assert found.found >= 0.75
    assert sum(item.is_right for item in answers) / len(answers) >= 0.5
    assert all(not item.result.dropped_quotes for item in answers)
