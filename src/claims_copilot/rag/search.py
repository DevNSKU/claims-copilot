"""Find the clauses of one policy form that fit a question."""

from collections.abc import Collection, Sequence
from typing import Protocol

from sqlalchemy import Text, cast, func, literal, select
from sqlalchemy.dialects.postgresql import TSQUERY, insert
from sqlalchemy.orm import Session, sessionmaker

from claims_copilot.db.tables import PolicyClauseRow, PolicyFormRow
from claims_copilot.domain.policies import Clause, ClauseKind
from claims_copilot.rag.chunking import ParsedClause


class ClauseSearch(Protocol):
    def form_exists(self, form_code: str) -> bool: ...

    def search(
        self, form_code: str, question: str, limit: int, kinds: Collection[ClauseKind] = ()
    ) -> list[Clause]: ...

    def of_kind(self, form_code: str, kinds: Collection[ClauseKind]) -> list[Clause]: ...


def to_clause(row: PolicyClauseRow, score: float | None = None) -> Clause:
    return Clause(
        id=row.id,
        section_id=row.section_id,
        heading=row.heading,
        heading_path=row.heading_path,
        kind=ClauseKind(row.kind),
        text=row.text,
        score=score,
    )


class PostgresClauseSearch:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def add_form(self, form_code: str, clauses: Sequence[ParsedClause]) -> int:
        """Save the clauses of a form that is already there. Clauses already saved are kept."""
        with self._sessions.begin() as session:
            form_id = session.scalars(
                select(PolicyFormRow.id).where(PolicyFormRow.code == form_code)
            ).one()
            rows = [
                {**clause.model_dump(mode="json"), "form_id": form_id, "ordinal": ordinal}
                for ordinal, clause in enumerate(clauses)
            ]
            added = (
                insert(PolicyClauseRow)
                .values(rows)
                .on_conflict_do_nothing()
                .returning(PolicyClauseRow.id)
            )
            return len(session.scalars(added).all())

    def form_exists(self, form_code: str) -> bool:
        with self._sessions() as session:
            found = select(PolicyFormRow.id).where(PolicyFormRow.code == form_code)
            return session.scalar(found) is not None

    def search(
        self, form_code: str, question: str, limit: int, kinds: Collection[ClauseKind] = ()
    ) -> list[Clause]:
        # Any shared word counts. A letter never has all of its words in one clause.
        every_word = cast(func.plainto_tsquery("english", question), Text)
        any_word = cast(func.replace(every_word, "&", "|"), TSQUERY)
        score = func.ts_rank_cd(PolicyClauseRow.search_text, any_word, literal(1))
        matches = (
            select(PolicyClauseRow, score)
            .join(PolicyFormRow, PolicyFormRow.id == PolicyClauseRow.form_id)
            .where(
                PolicyFormRow.code == form_code,
                PolicyClauseRow.search_text.bool_op("@@")(any_word),
            )
            .order_by(score.desc(), PolicyClauseRow.ordinal)
            .limit(limit)
        )
        if kinds:
            matches = matches.where(PolicyClauseRow.kind.in_([kind.value for kind in kinds]))
        with self._sessions() as session:
            return [to_clause(row, float(points)) for row, points in session.execute(matches)]

    def of_kind(self, form_code: str, kinds: Collection[ClauseKind]) -> list[Clause]:
        matches = (
            select(PolicyClauseRow)
            .join(PolicyFormRow, PolicyFormRow.id == PolicyClauseRow.form_id)
            .where(
                PolicyFormRow.code == form_code,
                PolicyClauseRow.kind.in_([kind.value for kind in kinds]),
            )
            .order_by(PolicyClauseRow.ordinal)
        )
        with self._sessions() as session:
            return [to_clause(row) for row in session.scalars(matches)]
