from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from claims_copilot.db.policies import PolicyRepository
from claims_copilot.domain.models import PolicyNumber
from claims_copilot.domain.policies import Policy

router = APIRouter(prefix="/api/v1/policies", tags=["policies"])


def get_policy_repository(request: Request) -> PolicyRepository:
    repository: PolicyRepository = request.app.state.policy_repository
    return repository


@router.get("/{policy_number}", response_model=Policy)
def get_policy(
    policy_number: PolicyNumber,
    repository: Annotated[PolicyRepository, Depends(get_policy_repository)],
) -> Policy:
    policy = repository.get(policy_number)
    if policy is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Policy {policy_number} was not found.")
    return policy
