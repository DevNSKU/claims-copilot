from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from claims_copilot.assess import service
from claims_copilot.assess.service import UNEXPECTED, Assessor
from claims_copilot.db.assessments import AssessmentStore
from claims_copilot.domain.assessments import Assessment, AssessmentStatus
from claims_copilot.domain.models import utc_now


class AwayDatabase:
    """Fails at first, like a database that restarts."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.saved: list[str | None] = []

    def document(self, _: object) -> None:
        raise OperationalError("select", {}, Exception("away"))

    def finish(self, _: object, error: str | None) -> None:
        if self.failures:
            self.failures -= 1
            raise OperationalError("update", {}, Exception("away"))
        self.saved.append(error)


def run_with(database: AwayDatabase) -> None:
    unused = cast(Any, None)
    store = cast(AssessmentStore, database)
    assessment = Assessment(
        id=uuid4(), claim_id=uuid4(), status=AssessmentStatus.QUEUED, created_at=utc_now()
    )
    Assessor(unused, unused, unused, store, unused).run(assessment)


def test_failure_is_saved_when_the_database_is_back(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(service, "sleep", waits.append)
    database = AwayDatabase(failures=2)

    run_with(database)

    assert database.saved == [UNEXPECTED]
    assert waits == [2, 5]


def test_gives_up_when_the_database_stays_away(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "sleep", lambda _: None)

    with pytest.raises(OperationalError):
        run_with(AwayDatabase(failures=99))
