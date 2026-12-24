"""Assess a claim, look at the proposal, and decide. A decision is the only way to a payment."""

from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from claims_copilot.api.auth import Adjuster, current_user
from claims_copilot.api.claims import found, get_llm_provider
from claims_copilot.assess.service import Assessor
from claims_copilot.db.assessments import AssessmentStore
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.domain.assessments import Assessment
from claims_copilot.domain.models import (
    AuditEvent,
    Claim,
    ClaimChanges,
    DecisionAction,
    DecisionRequest,
    DecisionResult,
    PayeeCreate,
    Payment,
)
from claims_copilot.domain.proposals import Proposal
from claims_copilot.llm.base import LLMProvider

router = APIRouter(
    prefix="/api/v1/claims/{claim_id}", tags=["review"], dependencies=[Depends(current_user)]
)


def get_claims(request: Request) -> PostgresClaimRepository:
    claims: PostgresClaimRepository = request.app.state.claim_repository
    return claims


def get_assessments(request: Request) -> AssessmentStore:
    assessments: AssessmentStore = request.app.state.assessments
    return assessments


Claims = Annotated[PostgresClaimRepository, Depends(get_claims)]
Assessments = Annotated[AssessmentStore, Depends(get_assessments)]


def get_assessor(
    request: Request,
    claims: Claims,
    assessments: Assessments,
    provider: Annotated[LLMProvider, Depends(get_llm_provider)],
) -> Assessor:
    state = request.app.state
    return Assessor(claims, state.policy_repository, state.clause_search, assessments, provider)


class DecisionBody(BaseModel):
    """The payable amount is not here: it always comes from the proposal."""

    model_config = ConfigDict(extra="forbid")

    action: DecisionAction
    proposal_version: int = Field(ge=1, description="The version you looked at.")
    split: list[PayeeCreate] | None = Field(
        default=None, description="Only to change the proposed split, or to fill in empty shares."
    )
    reason: str | None = Field(
        default=None,
        description="Needed unless you approve what was proposed.",
        max_length=2000,
    )


class Payments(BaseModel):
    items: list[Payment]


class History(BaseModel):
    items: list[AuditEvent]
    total: int
    limit: int
    offset: int
    ai_cost_usd: Decimal | None = Field(
        description="What the AI cost for this claim so far. Null if a price is not known."
    )


@router.patch("/fields", response_model=Claim)
def correct_details(
    claim_id: UUID,
    changes: ClaimChanges,
    response: Response,
    claims: Claims,
    adjuster: Adjuster,
    if_match: Annotated[
        str, Header(pattern=r'^"\d{1,9}"$', description='The version you looked at, as "3".')
    ],
) -> Claim:
    """Correct details. The claim then needs a new assessment."""
    claim = found(
        claims.correct(claim_id, changes, int(if_match.strip('"')), adjuster.id), claim_id
    )
    response.headers["ETag"] = f'"{claim.version}"'
    return claim


@router.post("/assessments", status_code=status.HTTP_202_ACCEPTED, response_model=Assessment)
def start_assessment(
    claim_id: UUID,
    response: Response,
    background: BackgroundTasks,
    adjuster: Adjuster,
    assessor: Annotated[Assessor, Depends(get_assessor)],
) -> Assessment:
    """Start the assistant in the background. Ask for the assessment again to see its progress."""
    assessment = assessor.assessments.start(claim_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Claim {claim_id} was not found.")
    background.add_task(assessor.run, assessment)
    response.headers["Location"] = f"/api/v1/claims/{claim_id}/assessments/{assessment.id}"
    return assessment


@router.get("/assessments/{assessment_id}", response_model=Assessment)
def get_assessment(claim_id: UUID, assessment_id: UUID, assessments: Assessments) -> Assessment:
    assessment = assessments.get(claim_id, assessment_id)
    if assessment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The assessment was not found.")
    return assessment


@router.get("/proposal", response_model=Proposal)
def get_proposal(claim_id: UUID, assessments: Assessments) -> Proposal:
    proposal = assessments.latest_proposal(claim_id)
    if proposal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This claim has no proposal yet.")
    return proposal


REPLAY: dict[int | str, dict[str, Any]] = {
    200: {"model": DecisionResult, "description": "A retry: the first result, nothing new."}
}


@router.post(
    "/decision",
    status_code=status.HTTP_201_CREATED,
    response_model=DecisionResult,
    responses=REPLAY,
)
def decide(
    claim_id: UUID,
    body: DecisionBody,
    response: Response,
    claims: Claims,
    adjuster: Adjuster,
    idempotency_key: Annotated[
        str, Header(pattern=r"^[!-~]{1,200}$", description="A new random value for each decision.")
    ],
) -> DecisionResult:
    """Approve, reject or ask for information. Only an approval makes payment records."""
    try:
        request = DecisionRequest(**body.model_dump())
    except ValidationError as error:
        raise RequestValidationError(error.errors()) from error
    decided = claims.decide_once(claim_id, request, adjuster.id, idempotency_key)
    if decided is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Claim {claim_id} was not found.")
    result, is_new = decided
    if not is_new:
        response.status_code = status.HTTP_200_OK
    return result


@router.get("/payments", response_model=Payments)
def get_payments(claim_id: UUID, claims: Claims) -> Payments:
    found(claims.get(claim_id), claim_id)
    return Payments(items=list(claims.payments(claim_id)))


@router.get("/audit", response_model=History)
def get_history(
    claim_id: UUID,
    claims: Claims,
    assessments: Assessments,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> History:
    """Everything that happened to the claim, oldest first."""
    found(claims.get(claim_id), claim_id)
    events = claims.history(claim_id)
    return History(
        items=list(events[offset : offset + limit]),
        total=len(events),
        limit=limit,
        offset=offset,
        ai_cost_usd=assessments.cost(claim_id),
    )
