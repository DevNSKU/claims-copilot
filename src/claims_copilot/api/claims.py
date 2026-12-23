from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel

from claims_copilot.api.problems import MAX_REQUEST_BYTES
from claims_copilot.db.repositories import ClaimRepository
from claims_copilot.domain.models import Claim, ClaimCreate
from claims_copilot.ingest.document import MAX_BYTES, read_upload

router = APIRouter(prefix="/api/v1/claims", tags=["claims"], max_body_size=MAX_REQUEST_BYTES)


def get_claim_repository(request: Request) -> ClaimRepository:
    repository: ClaimRepository = request.app.state.claim_repository
    return repository


Repository = Annotated[ClaimRepository, Depends(get_claim_repository)]


class ClaimPage(BaseModel):
    items: list[Claim]
    total: int
    limit: int
    offset: int


@router.post("", status_code=status.HTTP_201_CREATED, response_model=Claim)
def create_claim(body: ClaimCreate, response: Response, repository: Repository) -> Claim:
    claim = repository.add(Claim(**body.model_dump()))
    response.headers["Location"] = f"{router.prefix}/{claim.id}"
    return claim


@router.post("/upload", status_code=status.HTTP_201_CREATED, response_model=Claim)
def upload_claim(file: UploadFile, response: Response, repository: Repository) -> Claim:
    """Start a claim from a PDF or plain text file. Its details are filled in later."""
    upload = read_upload(file.filename, file.file.read(MAX_BYTES + 1))
    claim = repository.add(Claim(), upload)
    response.headers["Location"] = f"{router.prefix}/{claim.id}"
    return claim


@router.get("", response_model=ClaimPage)
def list_claims(
    repository: Repository,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ClaimPage:
    items, total = repository.list(limit=limit, offset=offset)
    return ClaimPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/{claim_id}", response_model=Claim)
def get_claim(claim_id: UUID, repository: Repository) -> Claim:
    claim = repository.get(claim_id)
    if claim is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Claim {claim_id} was not found.")
    return claim
