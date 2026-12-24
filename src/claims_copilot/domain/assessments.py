"""One run of the assistant over a claim, from reading the document to a proposal."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import Field

from claims_copilot.domain.models import DomainModel


class AssessmentStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AssessmentStep(StrEnum):
    READING = "reading"
    CHECKING_POLICY = "checking_policy"
    PROPOSING = "proposing"


class Assessment(DomainModel):
    id: UUID
    claim_id: UUID
    status: AssessmentStatus
    step: AssessmentStep | None = None
    error: str | None = Field(default=None, description="What went wrong, safe to show.")
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def is_active(self) -> bool:
        return self.status in (AssessmentStatus.QUEUED, AssessmentStatus.RUNNING)


class AssessmentRunningError(Exception):
    def __init__(self) -> None:
        super().__init__("This claim is already being assessed.")


class ClaimChangedError(Exception):
    def __init__(self) -> None:
        super().__init__("The claim changed while it was being assessed. Assess it again.")
