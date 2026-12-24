"""Policies: what an insured person has cover for, how much, and between which dates."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import Field, model_validator

from claims_copilot.domain.models import (
    Claim,
    ClaimWarning,
    Currency,
    DomainModel,
    Money,
    PolicyNumber,
    TwoDecimals,
    WarningCode,
)

Deductible = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2), TwoDecimals]


class ClauseKind(StrEnum):
    COVERAGE = "coverage"
    EXCLUSION = "exclusion"
    CONDITION = "condition"
    DEFINITION = "definition"
    DEDUCTIBLE = "deductible"
    LIMIT = "limit"


class PolicyForm(DomainModel):
    """The standard wording that many policies share."""

    code: str = Field(min_length=1, max_length=50)
    title: str = Field(min_length=1, max_length=200)
    source_url: str | None = None
    licence: str = Field(min_length=1, max_length=200)


class Policy(DomainModel):
    policy_number: PolicyNumber
    form_code: str = Field(description="The policy wording that applies.")
    insured_name: str = Field(min_length=1, max_length=200)
    mortgagee_name: str | None = Field(default=None, min_length=1, max_length=200)
    coverage_limit: Money = Field(description="The most the policy pays for one loss.")
    deductible: Deductible = Field(description="The part of a loss the insured person pays.")
    currency: Currency = Currency.USD
    start_date: date = Field(description="The first day with cover.")
    end_date: date = Field(description="The day the cover ends. This day is not covered.")

    @model_validator(mode="after")
    def ends_after_it_starts(self) -> Self:
        if self.end_date <= self.start_date:
            raise ValueError("a policy must end after it starts")
        return self

    def active_on(self, day: date) -> bool:
        return self.start_date <= day < self.end_date


class Clause(DomainModel):
    """One numbered rule of a policy form."""

    id: UUID
    section_id: str = Field(description="The clause number in the policy, such as III.A.")
    heading: str
    heading_path: str
    kind: ClauseKind
    text: str
    score: float | None = Field(default=None, description="Higher fits the search better.")


def policy_warnings(claim: Claim, policy: Policy | None) -> list[ClaimWarning]:
    """What a person should check about the claim's policy. Nothing until its number is known."""
    if claim.policy_number is None:
        return []
    if policy is None:
        return [ClaimWarning(code=WarningCode.POLICY_NOT_FOUND)]
    if claim.loss_date is not None and not policy.active_on(claim.loss_date):
        return [ClaimWarning(code=WarningCode.POLICY_NOT_ACTIVE)]
    return []
