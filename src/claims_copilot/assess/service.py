"""Run an assessment: read the document, check the policy, and propose an outcome."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from time import sleep

from sqlalchemy.exc import OperationalError

from claims_copilot.assess.propose import clauses_for, propose
from claims_copilot.db.assessments import AssessmentStore
from claims_copilot.db.policies import PolicyRepository
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.domain.assessments import Assessment, AssessmentStep, ClaimChangedError
from claims_copilot.domain.models import ActorKind, Claim, ClaimStatus
from claims_copilot.domain.states import InvalidTransitionError, WrongStatusError
from claims_copilot.ingest.hidden import has_hidden_text
from claims_copilot.ingest.service import read_claim
from claims_copilot.llm.base import LLMError, LLMProvider, LLMSetupError
from claims_copilot.llm.record import RecordingProvider
from claims_copilot.rag.search import ClauseSearch

logger = logging.getLogger(__name__)

AI_UNAVAILABLE = "The AI could not be used. The claim is safe. Please try again later."
UNEXPECTED = "Something went wrong. Please try again later."
# About two minutes in all. A database that restarts is usually back by then.
RETRY_AFTER_SECONDS = (2, 5, 10, 20, 30, 60)


@dataclass(frozen=True)
class Assessor:
    claims: PostgresClaimRepository
    policies: PolicyRepository
    clauses: ClauseSearch
    assessments: AssessmentStore
    provider: LLMProvider
    today: Callable[[], date] = date.today

    def run(self, assessment: Assessment) -> None:
        """Runs in the background, so every problem is saved for the adjuster to see."""
        error = None
        try:
            self._assess(assessment)
        except LLMError as problem:
            logger.error("The AI could not be used: %s", problem)
            error = str(problem) if isinstance(problem, LLMSetupError) else AI_UNAVAILABLE
        except (ClaimChangedError, InvalidTransitionError, WrongStatusError):
            error = str(ClaimChangedError())
        except Exception:
            logger.exception("Assessment %s failed", assessment.id)
            error = UNEXPECTED
        self._finish(assessment, error)

    def _finish(self, assessment: Assessment, error: str | None) -> None:
        """Keep trying while the database is away, or the claim would look busy for a long time."""
        for seconds in RETRY_AFTER_SECONDS:
            try:
                return self.assessments.finish(assessment.id, error)
            except OperationalError:
                logger.warning("The database is away. Trying again in %s seconds", seconds)
                sleep(seconds)
        self.assessments.finish(assessment.id, error)

    def _assess(self, assessment: Assessment) -> None:
        claim_id = assessment.claim_id
        provider = RecordingProvider(
            self.provider, lambda call: self.assessments.save_call(claim_id, call)
        )
        document = self.assessments.document(claim_id)
        claim = self.claims.get(claim_id)
        assert claim is not None

        if claim.status == ClaimStatus.RECEIVED:
            self.assessments.set_step(assessment.id, AssessmentStep.READING)
            claim = self._read(claim, document is not None, provider)
        if claim.status != ClaimStatus.EXTRACTED:
            return

        self.assessments.set_step(assessment.id, AssessmentStep.CHECKING_POLICY)
        assert claim.policy_number is not None and claim.loss_date is not None
        policy = self.policies.get(claim.policy_number)
        if policy is None or not policy.active_on(claim.loss_date):
            # The claim already carries a warning that says which of the two it is.
            self.claims.change_status(claim_id, ClaimStatus.NEEDS_INFO, ActorKind.SYSTEM)
            return

        self.assessments.set_step(assessment.id, AssessmentStep.PROPOSING)
        found = clauses_for(claim, policy.form_code, self.clauses)
        text, content = document or (None, b"")
        draft = propose(claim, policy, found, provider, text, has_hidden_text(content))
        self.assessments.save_proposal(claim_id, claim.version, draft)

    def _read(self, claim: Claim, has_document: bool, provider: LLMProvider) -> Claim:
        """Read the document, or use the details that were typed in."""
        if has_document:
            read = read_claim(claim.id, self.claims, provider, self.today())
        else:
            read = self.claims.change_status(claim.id, ClaimStatus.EXTRACTED, ActorKind.SYSTEM)
        assert read is not None
        return read
