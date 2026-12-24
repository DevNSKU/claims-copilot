"""Policy lookup: PostgreSQL for the app, in memory for fast API tests."""

from collections.abc import Collection, Sequence
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from claims_copilot.db.tables import PolicyFormRow, PolicyRow
from claims_copilot.domain.models import Currency
from claims_copilot.domain.policies import Policy, PolicyForm


class PolicyRepository(Protocol):
    def get(self, policy_number: str) -> Policy | None: ...


class InMemoryPolicyRepository:
    def __init__(self, policies: Sequence[Policy] = ()) -> None:
        self._policies = {policy.policy_number: policy for policy in policies}

    def get(self, policy_number: str) -> Policy | None:
        return self._policies.get(policy_number)


def policies_by_number(session: Session, numbers: Collection[str]) -> dict[str, Policy]:
    """The policies that exist, in one query however many numbers there are."""
    if not numbers:
        return {}
    matches = (
        select(PolicyRow, PolicyFormRow.code)
        .join(PolicyFormRow, PolicyFormRow.id == PolicyRow.form_id)
        .where(PolicyRow.policy_number.in_(numbers))
    )
    return {
        row.policy_number: Policy(
            policy_number=row.policy_number,
            form_code=form_code,
            insured_name=row.insured_name,
            mortgagee_name=row.mortgagee_name,
            coverage_limit=row.coverage_limit,
            deductible=row.deductible,
            currency=Currency(row.currency),
            start_date=row.start_date,
            end_date=row.end_date,
        )
        for row, form_code in session.execute(matches)
    }


class PostgresPolicyRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def get(self, policy_number: str) -> Policy | None:
        with self._sessions() as session:
            return policies_by_number(session, [policy_number]).get(policy_number)

    def add_missing(self, form: PolicyForm, policies: Sequence[Policy]) -> int:
        """Add the form and its policies, keep those already there, and return how many are new."""
        with self._sessions.begin() as session:
            session.execute(
                insert(PolicyFormRow).values(**form.model_dump()).on_conflict_do_nothing()
            )
            form_id = session.scalar(
                select(PolicyFormRow.id).where(PolicyFormRow.code == form.code)
            )
            rows = []
            for policy in policies:
                if policy.form_code != form.code:
                    raise ValueError(f"{policy.policy_number} does not use form {form.code}")
                rows.append({**policy.model_dump(exclude={"form_code"}), "form_id": form_id})
            if not rows:
                return 0
            added = insert(PolicyRow).values(rows).on_conflict_do_nothing().returning(PolicyRow.id)
            return len(session.scalars(added).all())
