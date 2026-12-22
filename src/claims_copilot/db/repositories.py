"""Claim storage. M1 keeps claims in memory; M2 adds a Postgres version with the same methods."""

from typing import Protocol
from uuid import UUID

from claims_copilot.domain.models import Claim


class ClaimRepository(Protocol):
    def add(self, claim: Claim) -> Claim: ...

    def get(self, claim_id: UUID) -> Claim | None: ...

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]: ...


class InMemoryClaimRepository:
    def __init__(self) -> None:
        self._claims: dict[UUID, Claim] = {}

    def add(self, claim: Claim) -> Claim:
        self._claims[claim.id] = claim
        return claim

    def get(self, claim_id: UUID) -> Claim | None:
        return self._claims.get(claim_id)

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]:
        in_order = enumerate(self._claims.values())
        newest_first = [
            claim
            for _, claim in sorted(in_order, key=lambda p: (p[1].created_at, p[0]), reverse=True)
        ]
        return newest_first[offset : offset + limit], len(newest_first)
