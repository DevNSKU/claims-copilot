"""Recognise a repeated request, so a retry returns the first result instead of acting twice."""

import json
from hashlib import sha256
from uuid import UUID

from claims_copilot.domain.models import DecisionRequest


class IdempotencyKeyReusedError(Exception):
    def __init__(self) -> None:
        super().__init__("This idempotency key was already used for a different request.")


def request_hash(claim_id: UUID, user_id: UUID, request: DecisionRequest) -> str:
    content = {
        "claim_id": str(claim_id),
        "user_id": str(user_id),
        "request": request.model_dump(mode="json"),
    }
    return sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
