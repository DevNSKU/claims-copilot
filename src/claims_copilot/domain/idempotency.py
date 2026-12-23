"""Recognise a repeated request, so a retry returns the first result instead of acting twice."""

import json
from hashlib import sha256
from typing import Any
from uuid import UUID

from claims_copilot.domain.models import ClaimCreate, ClaimDocument, DecisionRequest


class IdempotencyKeyReusedError(Exception):
    def __init__(self) -> None:
        super().__init__("This idempotency key was already used for a different request.")


def fingerprint(content: dict[str, Any]) -> str:
    return sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def new_claim_hash(source: ClaimCreate | ClaimDocument) -> str:
    if isinstance(source, ClaimDocument):
        return fingerprint({"upload": source.sha256, "filename": source.filename})
    return fingerprint({"create": source.model_dump(mode="json")})


def request_hash(claim_id: UUID, user_id: UUID, request: DecisionRequest) -> str:
    content = {
        "claim_id": str(claim_id),
        "user_id": str(user_id),
        "request": request.model_dump(mode="json"),
    }
    return fingerprint(content)
