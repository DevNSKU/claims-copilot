from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from claims_copilot.db.tables import ProposalRow
from claims_copilot.domain.models import Currency
from claims_copilot.domain.proposals import Amounts, Outcome, Proposal


def latest_proposal_row(session: Session, claim_id: UUID) -> ProposalRow | None:
    return session.scalar(
        select(ProposalRow)
        .where(ProposalRow.claim_id == claim_id)
        .order_by(ProposalRow.version.desc())
        .limit(1)
    )


def to_proposal(row: ProposalRow) -> Proposal:
    amounts = Amounts(
        covered_loss=row.covered_loss,
        limit=row.coverage_limit,
        after_limit=min(row.covered_loss, row.coverage_limit),
        deductible=row.deductible,
        payable=row.payable,
        currency=Currency(row.currency),
    )
    return Proposal.model_validate(
        {
            "id": row.id,
            "claim_id": row.claim_id,
            "version": row.version,
            "outcome": Outcome(row.outcome),
            "reason": row.reason,
            "amounts": amounts,
            "split": row.split,
            "citations": row.citations,
            "warnings": row.warnings,
            "model": row.model,
            "created_at": row.created_at,
        }
    )
