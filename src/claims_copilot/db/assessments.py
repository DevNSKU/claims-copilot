"""Save assessments, proposals and AI calls."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from claims_copilot.db.proposals import latest_proposal_row, to_proposal
from claims_copilot.db.repositories import set_status
from claims_copilot.db.tables import (
    AssessmentRow,
    AuditEventRow,
    ClaimDocumentRow,
    ClaimRow,
    LLMCallRow,
    ProposalRow,
)
from claims_copilot.domain.assessments import (
    Assessment,
    AssessmentRunningError,
    AssessmentStatus,
    AssessmentStep,
    ClaimChangedError,
)
from claims_copilot.domain.models import ActorKind, ClaimStatus, utc_now
from claims_copilot.domain.proposals import Proposal, ProposalDraft
from claims_copilot.domain.states import WrongStatusError, check_transition
from claims_copilot.llm.record import LLMCall, cost_usd

# Longer than the slowest run: four questions to a local model, with four minutes for each.
STUCK_AFTER = timedelta(minutes=20)
STUCK = "The assessment stopped before it finished. Please start it again."
ASSESSABLE = (ClaimStatus.RECEIVED, ClaimStatus.EXTRACTED)
ACTIVE = (AssessmentStatus.QUEUED.value, AssessmentStatus.RUNNING.value)


def to_assessment(row: AssessmentRow) -> Assessment:
    return Assessment(
        id=row.id,
        claim_id=row.claim_id,
        status=AssessmentStatus(row.status),
        step=None if row.step is None else AssessmentStep(row.step),
        error=row.error,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


class AssessmentStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def start(self, claim_id: UUID) -> Assessment | None:
        """Queue an assessment. The database allows only one active one for each claim."""
        try:
            with self._sessions.begin() as session:
                claim = session.get(ClaimRow, claim_id, with_for_update=True)
                if claim is None:
                    return None
                if ClaimStatus(claim.status) not in ASSESSABLE:
                    raise WrongStatusError(ClaimStatus(claim.status), ASSESSABLE)
                self._close_stuck(session, claim_id)
                row = AssessmentRow(
                    id=uuid4(), claim_id=claim_id, status=AssessmentStatus.QUEUED.value
                )
                session.add(row)
                session.flush()
                return to_assessment(row)
        except IntegrityError as error:
            raise AssessmentRunningError from error

    def _close_stuck(self, session: Session, claim_id: UUID) -> None:
        """After a restart nothing works on an old assessment, so it must not block a new one."""
        stuck = select(AssessmentRow).where(
            AssessmentRow.claim_id == claim_id,
            AssessmentRow.status.in_(ACTIVE),
            AssessmentRow.created_at < utc_now() - STUCK_AFTER,
        )
        for row in session.scalars(stuck):
            row.status = AssessmentStatus.FAILED.value
            row.error, row.finished_at = STUCK, utc_now()
        session.flush()

    def set_step(self, assessment_id: UUID, step: AssessmentStep) -> None:
        with self._sessions.begin() as session:
            row = session.get_one(AssessmentRow, assessment_id)
            row.status, row.step = AssessmentStatus.RUNNING.value, step.value
            row.started_at = row.started_at or utc_now()

    def finish(self, assessment_id: UUID, error: str | None = None) -> None:
        with self._sessions.begin() as session:
            row = session.get_one(AssessmentRow, assessment_id)
            status = AssessmentStatus.FAILED if error else AssessmentStatus.SUCCEEDED
            row.status, row.error, row.finished_at = status.value, error, utc_now()

    def get(self, claim_id: UUID, assessment_id: UUID) -> Assessment | None:
        with self._sessions() as session:
            row = session.get(AssessmentRow, assessment_id)
            return None if row is None or row.claim_id != claim_id else to_assessment(row)

    def latest(self, claim_id: UUID) -> Assessment | None:
        newest = (
            select(AssessmentRow)
            .where(AssessmentRow.claim_id == claim_id)
            .order_by(AssessmentRow.created_at.desc())
            .limit(1)
        )
        with self._sessions() as session:
            row = session.scalar(newest)
            return None if row is None else to_assessment(row)

    def document(self, claim_id: UUID) -> tuple[str, bytes] | None:
        """The text and the original bytes of the claim's newest document."""
        newest = (
            select(ClaimDocumentRow.plain_text, ClaimDocumentRow.content)
            .where(ClaimDocumentRow.claim_id == claim_id)
            .order_by(ClaimDocumentRow.created_at.desc())
            .limit(1)
        )
        with self._sessions() as session:
            found = session.execute(newest).one_or_none()
            return None if found is None else (found[0], found[1])

    def save_proposal(self, claim_id: UUID, claim_version: int, draft: ProposalDraft) -> Proposal:
        """Save the proposal, the new status and the history, or none of them."""
        with self._sessions.begin() as session:
            claim = session.get_one(ClaimRow, claim_id, with_for_update=True)
            if claim.version != claim_version:
                raise ClaimChangedError
            check_transition(ClaimStatus(claim.status), ClaimStatus.PROPOSED)
            last = latest_proposal_row(session, claim_id)
            content = draft.model_dump(mode="json", include={"split", "citations", "warnings"})
            row = ProposalRow(
                id=uuid4(),
                claim_id=claim_id,
                version=last.version + 1 if last else 1,
                outcome=draft.outcome.value,
                reason=draft.reason,
                covered_loss=draft.amounts.covered_loss,
                coverage_limit=draft.amounts.limit,
                deductible=draft.amounts.deductible,
                payable=draft.amounts.payable,
                currency=draft.amounts.currency.value,
                model=draft.model,
                **content,
            )
            session.add(row)
            before = claim.status
            set_status(claim, ClaimStatus.PROPOSED)
            session.add(
                AuditEventRow(
                    claim_id=claim_id,
                    actor_kind=ActorKind.AI.value,
                    action="proposal_made",
                    before={"status": before},
                    after={
                        "status": claim.status,
                        "proposal_version": row.version,
                        "outcome": row.outcome,
                        "payable": str(row.payable),
                        "model": row.model,
                    },
                )
            )
            session.flush()
            return to_proposal(row)

    def latest_proposal(self, claim_id: UUID) -> Proposal | None:
        with self._sessions() as session:
            row = latest_proposal_row(session, claim_id)
            return None if row is None else to_proposal(row)

    def save_call(self, claim_id: UUID, call: LLMCall) -> None:
        reply = call.reply
        model = reply.model if reply else None
        tokens = (reply.input_tokens, reply.output_tokens) if reply else (0, 0)
        with self._sessions.begin() as session:
            session.add(
                LLMCallRow(
                    id=uuid4(),
                    claim_id=claim_id,
                    purpose=call.purpose,
                    model=model,
                    input_tokens=tokens[0],
                    output_tokens=tokens[1],
                    cost_usd=cost_usd(model, *tokens),
                    latency_ms=call.latency_ms,
                    status="ok" if reply else "error",
                    prompt=call.prompt,
                    answer=call.answer,
                )
            )

    def cost(self, claim_id: UUID) -> Decimal | None:
        """What the AI cost for this claim in US dollars, or None if a price is not known."""
        return self._total_cost(LLMCallRow.claim_id == claim_id)

    def cost_this_month(self) -> Decimal | None:
        """What the AI cost since the first day of this month (UTC), or None as above."""
        return self._total_cost(LLMCallRow.created_at >= func.date_trunc("month", func.now()))

    def _total_cost(self, calls: ColumnElement[bool]) -> Decimal | None:
        costs = select(LLMCallRow.cost_usd).where(calls, LLMCallRow.status == "ok")
        with self._sessions() as session:
            found = session.scalars(costs).all()
        known = [cost for cost in found if cost is not None]
        return sum(known, Decimal("0")) if len(known) == len(found) else None
