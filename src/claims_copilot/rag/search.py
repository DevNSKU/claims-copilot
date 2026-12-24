"""Find the clauses of one policy form that fit a question, by its words and by its meaning."""

from collections.abc import Collection, Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import Float, Select, Text, cast, func, literal, select
from sqlalchemy.dialects.postgresql import TSQUERY, insert
from sqlalchemy.orm import Session, sessionmaker

from claims_copilot.db.tables import PolicyClauseRow, PolicyFormRow
from claims_copilot.domain.policies import Clause, ClauseKind
from claims_copilot.rag.chunking import ParsedClause
from claims_copilot.rag.embed import Embedder

CANDIDATES = 20
# A usual value for joining two ranked lists: a first place counts only a little more than a second.
RANK_OFFSET = 60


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
    """Without an embedder, clauses are found by their words only."""

    def __init__(self, sessions: sessionmaker[Session], embedder: Embedder | None = None) -> None:
        self._sessions = sessions
        self._embedder = embedder

    @property
    def uses_meaning(self) -> bool:
        return self._embedder is not None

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

    def add_embeddings(self) -> int:
        """Work out the vectors that are still missing, also for clauses saved before."""
        if self._embedder is None:
            return 0
        with self._sessions.begin() as session:
            missing = select(PolicyClauseRow).where(PolicyClauseRow.embedding.is_(None))
            rows = session.scalars(missing).all()
            if rows:
                vectors = self._embedder.passages([f"{row.heading}. {row.text}" for row in rows])
                for row, vector in zip(rows, vectors, strict=True):
                    row.embedding = vector
            return len(rows)

    def form_exists(self, form_code: str) -> bool:
        with self._sessions() as session:
            found = select(PolicyFormRow.id).where(PolicyFormRow.code == form_code)
            return session.scalar(found) is not None

    def search(
        self, form_code: str, question: str, limit: int, kinds: Collection[ClauseKind] = ()
    ) -> list[Clause]:
        if not question.strip():
            return []
        lists = [by_words(question)]
        if self._embedder is not None:
            lists.append(by_meaning(self._embedder.question(question)))
        points: dict[UUID, float] = {}
        rows: dict[UUID, PolicyClauseRow] = {}
        with self._sessions() as session:
            for matches in lists:
                wanted = matches.join(
                    PolicyFormRow, PolicyFormRow.id == PolicyClauseRow.form_id
                ).where(PolicyFormRow.code == form_code)
                if kinds:
                    wanted = wanted.where(PolicyClauseRow.kind.in_([kind.value for kind in kinds]))
                for place, row in enumerate(session.scalars(wanted.limit(CANDIDATES)), start=1):
                    rows[row.id] = row
                    points[row.id] = points.get(row.id, 0) + 1 / (RANK_OFFSET + place)
        best = sorted(rows.values(), key=lambda row: (-points[row.id], row.ordinal))[:limit]
        return [to_clause(row, points[row.id]) for row in best]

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


def by_words(question: str) -> Select[PolicyClauseRow]:
    # Any shared word counts. A letter never has all of its words in one clause.
    every_word = cast(func.plainto_tsquery("english", question), Text)
    any_word = cast(func.replace(every_word, "&", "|"), TSQUERY)
    score = func.ts_rank_cd(PolicyClauseRow.search_text, any_word, literal(1), type_=Float)
    return (
        select(PolicyClauseRow)
        .where(PolicyClauseRow.search_text.bool_op("@@")(any_word))
        .order_by(score.desc(), PolicyClauseRow.ordinal)
    )


def by_meaning(vector: list[float]) -> Select[PolicyClauseRow]:
    return (
        select(PolicyClauseRow)
        .where(PolicyClauseRow.embedding.is_not(None))
        .order_by(PolicyClauseRow.embedding.cosine_distance(vector), PolicyClauseRow.ordinal)
    )
