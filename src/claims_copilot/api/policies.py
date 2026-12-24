from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from claims_copilot.api.auth import current_user
from claims_copilot.db.policies import PolicyRepository
from claims_copilot.domain.models import PolicyNumber
from claims_copilot.domain.policies import Clause, Policy
from claims_copilot.rag.search import ClauseSearch

router = APIRouter(prefix="/api/v1", tags=["policies"], dependencies=[Depends(current_user)])


def get_policy_repository(request: Request) -> PolicyRepository:
    repository: PolicyRepository = request.app.state.policy_repository
    return repository


def get_clause_search(request: Request) -> ClauseSearch:
    search: ClauseSearch = request.app.state.clause_search
    return search


class ClauseResults(BaseModel):
    items: list[Clause]


@router.get("/policies/{policy_number}", response_model=Policy)
def get_policy(
    policy_number: PolicyNumber,
    repository: Annotated[PolicyRepository, Depends(get_policy_repository)],
) -> Policy:
    policy = repository.get(policy_number)
    if policy is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Policy {policy_number} was not found.")
    return policy


@router.get("/policy-forms/{form_code}/clauses", response_model=ClauseResults)
def search_clauses(
    form_code: str,
    q: Annotated[str, Query(min_length=1, max_length=500, description="What to look for.")],
    search: Annotated[ClauseSearch, Depends(get_clause_search)],
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> ClauseResults:
    """The clauses of one policy form that fit best, best first."""
    if not search.form_exists(form_code):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Policy form {form_code} was not found.")
    return ClauseResults(items=search.search(form_code, q, limit))
