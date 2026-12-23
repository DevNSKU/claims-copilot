"""Read the document of a saved claim with an AI and save what it says."""

from datetime import date
from uuid import UUID

from claims_copilot.db.repositories import ClaimRepository
from claims_copilot.domain.models import Claim
from claims_copilot.ingest.extract import extract_claim
from claims_copilot.llm.base import LLMProvider


def read_claim(
    claim_id: UUID, repository: ClaimRepository, provider: LLMProvider, today: date
) -> Claim | None:
    """No database lock is held while the AI works; saving checks the claim's status again."""
    document = repository.document_to_read(claim_id)
    if document is None:
        return None
    return repository.save_extraction(claim_id, extract_claim(document, provider, today))
