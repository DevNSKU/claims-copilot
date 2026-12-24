"""Domain models for Claims Copilot. Money is always Decimal, never float."""

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Self
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

TwoDecimals = PlainSerializer(lambda value: f"{value:.2f}", return_type=str, when_used="json")
Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2), TwoDecimals]
SharePercent = Annotated[Decimal, Field(gt=0, le=100, max_digits=5, decimal_places=2), TwoDecimals]
PolicyNumber = Annotated[str, Field(pattern=r"^POL-\d{8}$")]


def utc_now() -> datetime:
    return datetime.now(UTC)


class ClaimStatus(StrEnum):
    RECEIVED = "RECEIVED"
    EXTRACTED = "EXTRACTED"
    NEEDS_INFO = "NEEDS_INFO"
    PROPOSED = "PROPOSED"
    PAID = "PAID"
    REJECTED = "REJECTED"


class Currency(StrEnum):
    USD = "USD"


class DocumentKind(StrEnum):
    PDF = "pdf"
    TEXT = "text"


class WarningCode(StrEnum):
    DUPLICATE_DOCUMENT = "duplicate_document"
    POLICY_NOT_FOUND = "policy_not_found"
    POLICY_NOT_ACTIVE = "policy_not_active"


class PayeeRole(StrEnum):
    INSURED = "insured"
    MORTGAGEE = "mortgagee"
    CONTRACTOR = "contractor"
    OTHER = "other"


class UserRole(StrEnum):
    ADMIN = "admin"
    ADJUSTER = "adjuster"
    VIEWER = "viewer"


class DecisionAction(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    REQUEST_INFO = "request_info"


class ActorKind(StrEnum):
    USER = "user"
    SYSTEM = "system"
    AI = "ai"


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class User(DomainModel):
    id: UUID
    username: str
    display_name: str
    role: UserRole


class UserCreate(DomainModel):
    username: str
    display_name: str
    role: UserRole

    @field_validator("username")
    @classmethod
    def username_is_simple(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,49}", value):
            raise ValueError("use 2 to 50 small letters, numbers, dots or dashes, such as m.lee")
        return value

    @field_validator("display_name")
    @classmethod
    def display_name_is_readable(cls, value: str) -> str:
        if not 1 <= len(value) <= 100 or not value.isprintable():
            raise ValueError("use 1 to 100 letters")
        return value


class ManagedUser(User):
    active: bool


class PayeeCreate(DomainModel):
    name: str = Field(min_length=1, max_length=200)
    role: PayeeRole
    share_percent: SharePercent


class Payee(DomainModel):
    """A saved payee. The role and share stay empty until someone decides them."""

    name: str = Field(min_length=1, max_length=200)
    role: PayeeRole | None = None
    share_percent: SharePercent | None = None


def check_shares(payees: list[PayeeCreate]) -> list[PayeeCreate]:
    total = sum((payee.share_percent for payee in payees), Decimal("0"))
    if total != Decimal("100"):
        raise ValueError(f"payee shares must add up to 100, got {total}")
    return payees


class ClaimCreate(DomainModel):
    policy_number: PolicyNumber
    claimant_name: str = Field(min_length=1, max_length=200)
    loss_date: date
    reported_amount: Money
    currency: Currency = Currency.USD
    description: str = Field(min_length=1, max_length=5000)
    payees: list[PayeeCreate] = Field(min_length=1)

    @field_validator("loss_date")
    @classmethod
    def loss_date_not_in_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("loss date cannot be in the future")
        return value

    @field_validator("payees")
    @classmethod
    def shares_add_up_to_100(cls, payees: list[PayeeCreate]) -> list[PayeeCreate]:
        return check_shares(payees)


class ClaimChanges(DomainModel):
    """Corrections by an adjuster. Details that are left out stay as they are."""

    policy_number: PolicyNumber | None = None
    claimant_name: str | None = Field(default=None, min_length=1, max_length=200)
    loss_date: date | None = None
    reported_amount: Money | None = None
    description: str | None = Field(default=None, min_length=1, max_length=5000)
    payees: list[Payee] | None = Field(default=None, min_length=1)
    reason: str = Field(min_length=1, max_length=2000, description="Why the details change.")

    @field_validator("loss_date")
    @classmethod
    def loss_date_not_in_future(cls, value: date | None) -> date | None:
        if value is not None and value > date.today():
            raise ValueError("loss date cannot be in the future")
        return value

    @field_validator("payees")
    @classmethod
    def known_shares_add_up(cls, payees: list[Payee] | None) -> list[Payee] | None:
        known = [payee.share_percent for payee in payees or [] if payee.share_percent is not None]
        if known and (len(known) != len(payees or []) or sum(known) != Decimal("100")):
            raise ValueError("give a share to every payee, adding up to 100, or to none of them")
        return payees

    @property
    def details(self) -> dict[str, Any]:
        return {
            name: getattr(self, name)
            for name in type(self).model_fields
            if name != "reason" and getattr(self, name) is not None
        }


Evidence = Annotated[
    str | None, Field(description="Exact words copied from the document that support the value.")
]


class ExtractedText(DomainModel):
    value: str | None = Field(default=None, description="null if the document does not say.")
    evidence: Evidence = None


class ExtractedDate(DomainModel):
    raw: str | None = Field(default=None, description="The date as written in the document.")
    value: date | None = Field(
        default=None, description="The date as YYYY-MM-DD, or null if the document does not say."
    )
    evidence: Evidence = None


class ExtractedMoney(DomainModel):
    raw: str | None = Field(default=None, description="The amount as written in the document.")
    value: Decimal | None = Field(
        default=None,
        description="The amount as a plain number such as 1234.50, or null if not given.",
    )
    evidence: Evidence = None


class ClaimExtraction(DomainModel):
    policy_number: ExtractedText = Field(
        default_factory=ExtractedText, description="Policy number, such as POL-12345678."
    )
    claimant_name: ExtractedText = Field(
        default_factory=ExtractedText, description="Full name of the person making the claim."
    )
    loss_date: ExtractedDate = Field(
        default_factory=ExtractedDate, description="The day the damage or loss happened."
    )
    reported_amount: ExtractedMoney = Field(
        default_factory=ExtractedMoney, description="The total amount claimed."
    )
    description: ExtractedText = Field(
        default_factory=ExtractedText, description="What happened, in one short sentence."
    )
    payee_names: list[ExtractedText] = Field(
        default_factory=list, description="Everyone the document asks to be paid."
    )


class SavedExtraction(DomainModel):
    """What the AI read, kept as it was, with what was missing or failed a check."""

    model: str | None = Field(default=None, description="The AI that read the document.")
    fields: ClaimExtraction | None
    missing: list[str]
    problems: list[str]


class ClaimDocument(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    kind: DocumentKind
    filename: str = Field(min_length=1, max_length=200)
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime = Field(default_factory=utc_now)


class ClaimWarning(DomainModel):
    """Something for a person to check. A warning never stops a claim."""

    code: WarningCode
    claim_number: str | None = Field(
        default=None, description="For duplicate_document, the first claim that has the same file."
    )


class Claim(DomainModel):
    """A saved claim. A claim that starts from a document has no details until it is read."""

    policy_number: PolicyNumber | None = None
    claimant_name: str | None = None
    loss_date: date | None = None
    reported_amount: Money | None = None
    currency: Currency = Currency.USD
    description: str | None = None
    payees: list[Payee] = Field(default_factory=list)
    documents: list[ClaimDocument] = Field(default_factory=list)
    warnings: list[ClaimWarning] = Field(default_factory=list)
    extraction: SavedExtraction | None = None
    id: UUID = Field(default_factory=uuid4)
    claim_number: str | None = Field(default=None, description="Set when the claim is saved.")
    status: ClaimStatus = ClaimStatus.RECEIVED
    version: int = Field(default=1, ge=1, description="Goes up by one on every change.")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=lambda data: data["created_at"])

    @property
    def missing_details(self) -> list[str]:
        details = ("policy_number", "claimant_name", "loss_date", "reported_amount", "description")
        missing = [name for name in details if getattr(self, name) is None]
        return missing if self.payees else [*missing, "payees"]


class DecisionRequest(DomainModel):
    action: DecisionAction
    payable: Money | None = Field(
        default=None,
        description="Only for a claim without a proposal. Otherwise it is the proposal's.",
    )
    proposal_version: int | None = Field(default=None, ge=1)
    split: list[PayeeCreate] | None = Field(default=None, min_length=1)
    reason: str | None = Field(default=None, min_length=1, max_length=2000)

    @field_validator("split")
    @classmethod
    def split_adds_up_to_100(cls, split: list[PayeeCreate] | None) -> list[PayeeCreate] | None:
        return None if split is None else check_shares(split)

    @model_validator(mode="after")
    def fields_match_action(self) -> Self:
        if self.action == DecisionAction.APPROVE:
            if (self.payable is None) == (self.proposal_version is None):
                raise ValueError("an approval needs a proposal version or a payable amount")
            return self
        if self.payable is not None or self.split is not None:
            raise ValueError("only an approval can have a payable amount or a split")
        if self.reason is None:
            raise ValueError("a reason is required unless the claim is approved")
        return self


class Decision(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    claim_id: UUID
    proposal_id: UUID | None = None
    action: DecisionAction
    reason: str | None = None
    split: list[Payee] | None = None
    split_changed: bool = False
    decided_by: UUID
    decided_at: datetime = Field(default_factory=utc_now)


class Payment(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    decision_id: UUID
    payee_name: str
    amount: Money
    currency: Currency = Currency.USD
    status: str = "created"
    created_at: datetime = Field(default_factory=utc_now)


class DecisionResult(DomainModel):
    claim: Claim
    decision: Decision
    payments: list[Payment]


class AuditEvent(DomainModel):
    claim_id: UUID | None = None
    actor_kind: ActorKind
    actor_user_id: UUID | None = None
    actor_name: str | None = None
    action: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    request_id: str | None = None
    at: datetime = Field(default_factory=utc_now)
