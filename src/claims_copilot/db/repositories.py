"""Claim storage: PostgreSQL for the app, in memory for fast API tests."""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from claims_copilot.db.tables import (
    AuditEventRow,
    ClaimDocumentRow,
    ClaimRow,
    DecisionRow,
    IdempotencyKeyRow,
    PayeeRow,
    PaymentRow,
)
from claims_copilot.domain.idempotency import IdempotencyKeyReusedError, request_hash
from claims_copilot.domain.models import (
    ActorKind,
    AuditEvent,
    Claim,
    ClaimDocument,
    ClaimStatus,
    Currency,
    Decision,
    DecisionAction,
    DecisionRequest,
    DecisionResult,
    DocumentKind,
    Payee,
    PayeeRole,
    Payment,
    SavedExtraction,
    utc_now,
)
from claims_copilot.domain.money import split_amount
from claims_copilot.domain.states import (
    DECISION_ONLY_STATUSES,
    STATUS_AFTER_DECISION,
    DecisionRequiredError,
    InvalidTransitionError,
    MissingDetailsError,
    WrongStatusError,
    check_transition,
    missing_for,
)
from claims_copilot.ingest.document import Upload
from claims_copilot.ingest.extract import ExtractionResult, fill_claim

AUDIT_ACTIONS = {
    DecisionAction.APPROVE: "decision_approved",
    DecisionAction.REJECT: "decision_rejected",
    DecisionAction.REQUEST_INFO: "info_requested",
}


class NoDocumentError(Exception):
    def __init__(self) -> None:
        super().__init__("This claim has no document to read.")


class ClaimRepository(Protocol):
    def add(self, claim: Claim, upload: Upload | None = None) -> Claim: ...

    def get(self, claim_id: UUID) -> Claim | None: ...

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]: ...

    def document_to_read(self, claim_id: UUID) -> str | None: ...

    def save_extraction(self, claim_id: UUID, result: ExtractionResult) -> Claim | None: ...


class InMemoryClaimRepository:
    def __init__(self) -> None:
        self._claims: dict[UUID, Claim] = {}
        self._texts: dict[UUID, str] = {}

    def add(self, claim: Claim, upload: Upload | None = None) -> Claim:
        saved = claim.model_copy(
            update={
                "claim_number": f"CLM-{1001 + len(self._claims)}",
                "documents": [upload.document] if upload else [],
            }
        )
        self._claims[saved.id] = saved
        if upload is not None:
            self._texts[saved.id] = upload.text
        return saved

    def get(self, claim_id: UUID) -> Claim | None:
        return self._claims.get(claim_id)

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]:
        in_order = enumerate(self._claims.values())
        newest_first = [
            claim
            for _, claim in sorted(in_order, key=lambda p: (p[1].created_at, p[0]), reverse=True)
        ]
        return newest_first[offset : offset + limit], len(newest_first)

    def document_to_read(self, claim_id: UUID) -> str | None:
        claim = self._claims.get(claim_id)
        if claim is None:
            return None
        if claim.status != ClaimStatus.RECEIVED:
            raise WrongStatusError(claim.status)
        if claim_id not in self._texts:
            raise NoDocumentError
        return self._texts[claim_id]

    def save_extraction(self, claim_id: UUID, result: ExtractionResult) -> Claim | None:
        claim = self._claims.get(claim_id)
        if claim is None:
            return None
        self._claims[claim_id] = fill_claim(claim, result)
        return self._claims[claim_id]


def to_payee_rows(payees: Sequence[Payee]) -> list[PayeeRow]:
    return [
        PayeeRow(
            position=position,
            name=payee.name,
            role=None if payee.role is None else payee.role.value,
            share_percent=payee.share_percent,
        )
        for position, payee in enumerate(payees)
    ]


def to_row(claim: Claim) -> ClaimRow:
    return ClaimRow(
        id=claim.id,
        status=claim.status.value,
        version=claim.version,
        policy_number=claim.policy_number,
        claimant_name=claim.claimant_name,
        loss_date=claim.loss_date,
        reported_amount=claim.reported_amount,
        currency=claim.currency.value,
        description=claim.description,
        created_at=claim.created_at,
        updated_at=claim.updated_at,
        payees=to_payee_rows(claim.payees),
    )


def to_document_row(upload: Upload) -> ClaimDocumentRow:
    document = upload.document
    return ClaimDocumentRow(
        id=document.id,
        kind=document.kind.value,
        filename=document.filename,
        size_bytes=document.size_bytes,
        sha256=document.sha256,
        content=upload.content,
        plain_text=upload.text,
        created_at=document.created_at,
    )


def to_claim(row: ClaimRow) -> Claim:
    return Claim(
        id=row.id,
        claim_number=row.claim_number,
        status=ClaimStatus(row.status),
        version=row.version,
        policy_number=row.policy_number,
        claimant_name=row.claimant_name,
        loss_date=row.loss_date,
        reported_amount=row.reported_amount,
        currency=Currency(row.currency),
        description=row.description,
        created_at=row.created_at,
        updated_at=row.updated_at,
        payees=[
            Payee(
                name=payee.name,
                role=None if payee.role is None else PayeeRole(payee.role),
                share_percent=payee.share_percent,
            )
            for payee in row.payees
        ],
        documents=[
            ClaimDocument(
                id=document.id,
                kind=DocumentKind(document.kind),
                filename=document.filename,
                size_bytes=document.size_bytes,
                sha256=document.sha256,
                created_at=document.created_at,
            )
            for document in row.documents
        ],
        extraction=(
            None if row.extraction is None else SavedExtraction.model_validate(row.extraction)
        ),
    )


def set_status(row: ClaimRow, new: ClaimStatus) -> None:
    row.status = new.value
    row.version += 1
    row.updated_at = utc_now()


def to_decision_row(decision: Decision) -> DecisionRow:
    split = decision.split
    return DecisionRow(
        id=decision.id,
        claim_id=decision.claim_id,
        action=decision.action.value,
        reason=decision.reason,
        split=None if split is None else [payee.model_dump(mode="json") for payee in split],
        decided_by=decision.decided_by,
        decided_at=decision.decided_at,
    )


def to_payment_row(payment: Payment, payee_id: UUID) -> PaymentRow:
    return PaymentRow(
        id=payment.id,
        decision_id=payment.decision_id,
        decision_action=DecisionAction.APPROVE.value,
        payee_id=payee_id,
        amount=payment.amount,
        currency=payment.currency.value,
        status=payment.status,
        created_at=payment.created_at,
    )


class PostgresClaimRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def add(self, claim: Claim, upload: Upload | None = None) -> Claim:
        with self._sessions.begin() as session:
            row = to_row(claim)
            if upload is not None:
                row.documents = [to_document_row(upload)]
            session.add(row)
            session.flush()
            saved = to_claim(row)
            session.add(
                AuditEventRow(
                    claim_id=claim.id,
                    actor_kind=ActorKind.SYSTEM.value,
                    action="claim_created",
                    after={"status": claim.status.value},
                )
            )
        return saved

    def change_status(self, claim_id: UUID, new: ClaimStatus, actor: ActorKind) -> Claim | None:
        if new in DECISION_ONLY_STATUSES:
            raise DecisionRequiredError(new)
        with self._sessions.begin() as session:
            row = session.get(ClaimRow, claim_id, with_for_update=True)
            if row is None:
                return None
            current = ClaimStatus(row.status)
            check_transition(current, new)
            missing = missing_for(to_claim(row), new)
            if missing:
                raise MissingDetailsError(new, missing)
            set_status(row, new)
            session.add(
                AuditEventRow(
                    claim_id=claim_id,
                    actor_kind=actor.value,
                    action="status_changed",
                    before={"status": current.value},
                    after={"status": new.value},
                )
            )
            return to_claim(row)

    def decide(
        self, claim_id: UUID, request: DecisionRequest, decided_by: UUID, idempotency_key: str
    ) -> DecisionResult | None:
        """Save the decision, its payments, the new status and the history, or none of them.

        The same request sent again with the same key returns the first result.
        """
        try:
            return self._decide(claim_id, request, decided_by, idempotency_key)
        except IntegrityError as error:
            diag = getattr(error.orig, "diag", None)
            if getattr(diag, "constraint_name", None) == "pk_idempotency_keys":
                raise IdempotencyKeyReusedError from error
            raise

    def _decide(
        self, claim_id: UUID, request: DecisionRequest, decided_by: UUID, idempotency_key: str
    ) -> DecisionResult | None:
        fingerprint = request_hash(claim_id, decided_by, request)
        with self._sessions.begin() as session:
            row = session.get(ClaimRow, claim_id, with_for_update=True)
            if row is None:
                return None
            saved = session.get(IdempotencyKeyRow, idempotency_key)
            if saved is not None:
                if saved.request_hash != fingerprint:
                    raise IdempotencyKeyReusedError
                return DecisionResult.model_validate(saved.response_body)

            current = ClaimStatus(row.status)
            new = STATUS_AFTER_DECISION[request.action]
            if current != ClaimStatus.PROPOSED:
                raise InvalidTransitionError(current, new)
            check_transition(current, new)

            approved = request.action == DecisionAction.APPROVE
            decision = Decision(
                claim_id=claim_id,
                action=request.action,
                reason=request.reason,
                split=to_claim(row).payees if approved else None,
                decided_by=decided_by,
            )
            session.add(to_decision_row(decision))
            session.flush()

            payments = []
            if request.payable is not None:
                shares = [p.share_percent for p in row.payees if p.share_percent is not None]
                amounts = split_amount(request.payable, shares)
                for payee, amount in zip(row.payees, amounts, strict=True):
                    if amount == 0:
                        continue
                    payment = Payment(
                        decision_id=decision.id,
                        payee_name=payee.name,
                        amount=amount,
                        currency=Currency(row.currency),
                    )
                    payments.append(payment)
                    session.add(to_payment_row(payment, payee.id))

            set_status(row, new)
            session.add(
                AuditEventRow(
                    claim_id=claim_id,
                    actor_kind=ActorKind.USER.value,
                    actor_user_id=decided_by,
                    action=AUDIT_ACTIONS[request.action],
                    before={"status": current.value},
                    after={"status": new.value, "decision_id": str(decision.id)},
                )
            )
            result = DecisionResult(claim=to_claim(row), decision=decision, payments=payments)
            session.add(
                IdempotencyKeyRow(
                    key=idempotency_key,
                    user_id=decided_by,
                    request_hash=fingerprint,
                    response_body=result.model_dump(mode="json"),
                )
            )
            return result

    def document_to_read(self, claim_id: UUID) -> str | None:
        latest = (
            select(ClaimDocumentRow.plain_text)
            .where(ClaimDocumentRow.claim_id == claim_id)
            .order_by(ClaimDocumentRow.created_at.desc())
            .limit(1)
        )
        with self._sessions() as session:
            row = session.get(ClaimRow, claim_id)
            if row is None:
                return None
            if row.status != ClaimStatus.RECEIVED:
                raise WrongStatusError(ClaimStatus(row.status))
            document = session.scalar(latest)
            if document is None:
                raise NoDocumentError
            return document

    def save_extraction(self, claim_id: UUID, result: ExtractionResult) -> Claim | None:
        """Save the details, the new status and the history, or none of them."""
        with self._sessions.begin() as session:
            row = session.get(ClaimRow, claim_id, with_for_update=True)
            if row is None:
                return None
            before = to_claim(row)
            after = fill_claim(before, result)
            assert after.extraction is not None
            row.policy_number = after.policy_number
            row.claimant_name = after.claimant_name
            row.loss_date = after.loss_date
            row.reported_amount = after.reported_amount
            row.description = after.description
            row.extraction = after.extraction.model_dump(mode="json")
            row.status = after.status.value
            row.version = after.version
            row.updated_at = after.updated_at
            row.payees.clear()
            session.flush()
            row.payees = to_payee_rows(after.payees)
            session.add(
                AuditEventRow(
                    claim_id=claim_id,
                    actor_kind=ActorKind.AI.value,
                    action="document_read",
                    before={"status": before.status.value},
                    after={
                        "status": after.status.value,
                        "missing": result.missing,
                        "problems": result.problems,
                        "model": result.replies[-1].model if result.replies else None,
                        "input_tokens": sum(reply.input_tokens for reply in result.replies),
                        "output_tokens": sum(reply.output_tokens for reply in result.replies),
                    },
                )
            )
            session.flush()
            return to_claim(row)

    def history(self, claim_id: UUID) -> Sequence[AuditEvent]:
        events = (
            select(AuditEventRow)
            .where(AuditEventRow.claim_id == claim_id)
            .order_by(AuditEventRow.id)
        )
        with self._sessions() as session:
            return [
                AuditEvent(
                    claim_id=row.claim_id,
                    actor_kind=ActorKind(row.actor_kind),
                    actor_user_id=row.actor_user_id,
                    action=row.action,
                    before=row.before,
                    after=row.after,
                    at=row.at,
                )
                for row in session.scalars(events)
            ]

    def get(self, claim_id: UUID) -> Claim | None:
        with self._sessions() as session:
            row = session.get(ClaimRow, claim_id)
            return to_claim(row) if row else None

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]:
        page = (
            select(ClaimRow)
            .options(selectinload(ClaimRow.payees), selectinload(ClaimRow.documents))
            .order_by(ClaimRow.created_at.desc(), ClaimRow.id.desc())
            .limit(limit)
            .offset(offset)
        )
        with self._sessions() as session:
            total = session.scalar(select(func.count()).select_from(ClaimRow)) or 0
            return [to_claim(row) for row in session.scalars(page)], total
