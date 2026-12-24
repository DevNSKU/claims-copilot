"""What the system suggests for a claim. Only an adjuster's decision can act on it."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field

from claims_copilot.domain.models import (
    Claim,
    Currency,
    DomainModel,
    Money,
    PayeeRole,
    SharePercent,
    TwoDecimals,
    utc_now,
)
from claims_copilot.domain.money import split_amount
from claims_copilot.domain.policies import Policy

MoneyOrZero = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2), TwoDecimals]


class Outcome(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    NEEDS_INFO = "NEEDS_INFO"


class ProposalWarningCode(StrEnum):
    INSTRUCTION_IN_DOCUMENT = "instruction_in_document"
    HIDDEN_TEXT = "hidden_text"
    LARGER_AMOUNT_IN_DOCUMENT = "larger_amount_in_document"
    ABOVE_LIMIT = "above_limit"
    CLAIMANT_NOT_INSURED = "claimant_not_insured"
    PAYEE_NOT_ON_POLICY = "payee_not_on_policy"
    QUOTE_NOT_IN_POLICY = "quote_not_in_policy"


class ProposalWarning(DomainModel):
    code: ProposalWarningCode
    message: str


class Citation(DomainModel):
    section_id: str
    heading: str
    quote: str


class Amounts(DomainModel):
    """How the payable amount is worked out, step by step. The AI never does this."""

    covered_loss: Money
    limit: Money
    after_limit: MoneyOrZero
    deductible: MoneyOrZero
    payable: MoneyOrZero
    currency: Currency = Currency.USD


class ProposedPayee(DomainModel):
    """The share and amount stay empty when a person has to decide them."""

    name: str
    role: PayeeRole | None = None
    share_percent: SharePercent | None = None
    amount: MoneyOrZero | None = None


class ProposalDraft(DomainModel):
    outcome: Outcome
    reason: str = Field(min_length=1, max_length=2000)
    amounts: Amounts
    split: list[ProposedPayee]
    citations: list[Citation]
    warnings: list[ProposalWarning]
    model: str | None = Field(default=None, description="The AI that suggested the outcome.")


class Proposal(ProposalDraft):
    id: UUID = Field(default_factory=uuid4)
    claim_id: UUID
    version: int = Field(ge=1)
    label: Literal["proposal"] = "proposal"
    created_at: datetime = Field(default_factory=utc_now)


def work_out_amounts(loss: Decimal, policy: Policy) -> Amounts:
    """The loss, but not more than the limit, minus the deductible, and never below zero."""
    after_limit = min(loss, policy.coverage_limit)
    return Amounts(
        covered_loss=loss,
        limit=policy.coverage_limit,
        after_limit=after_limit,
        deductible=policy.deductible,
        payable=max(after_limit - policy.deductible, Decimal("0")),
        currency=policy.currency,
    )


def propose_split(claim: Claim, policy: Policy, payable: Decimal) -> list[ProposedPayee]:
    """Amounts for each payee, if every share is known. Roles come from the policy if missing."""
    on_policy = {policy.insured_name: PayeeRole.INSURED}
    if policy.mortgagee_name is not None:
        on_policy[policy.mortgagee_name] = PayeeRole.MORTGAGEE
    shares = [payee.share_percent for payee in claim.payees if payee.share_percent is not None]
    amounts: list[Decimal | None] = [None] * len(claim.payees)
    if len(shares) == len(claim.payees):
        amounts = [*split_amount(payable, shares)] if payable else [Decimal("0")] * len(shares)
    return [
        ProposedPayee(
            name=payee.name,
            role=payee.role or on_policy.get(payee.name),
            share_percent=payee.share_percent,
            amount=amount,
        )
        for payee, amount in zip(claim.payees, amounts, strict=True)
    ]
