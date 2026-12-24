"""Claim storage: PostgreSQL for the app, in memory for fast API tests."""

from collections.abc import Sequence
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, selectinload, sessionmaker

from claims_copilot.db.policies import policies_by_number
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
    ClaimWarning,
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
    WarningCode,
    utc_now,
)
from claims_copilot.domain.money import split_amount
from claims_copilot.domain.policies import Policy, policy_warnings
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
from claims_copilot.ingest.document import StoredFile, Upload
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

    def add_once(
        self, claim: Claim, upload: Upload | None, key: str, request_hash: str
    ) -> tuple[Claim, bool]: ...

    def get(self, claim_id: UUID) -> Claim | None: ...

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]: ...

    def stored_file(self, claim_id: UUID) -> StoredFile | None: ...

    def document_to_read(self, claim_id: UUID) -> str | None: ...

    def save_extraction(self, claim_id: UUID, result: ExtractionResult) -> Claim | None: ...


class InMemoryClaimRepository:
    def __init__(self, policies: Sequence[Policy] = ()) -> None:
        self._policies = {policy.policy_number: policy for policy in policies}
        self._claims: dict[UUID, Claim] = {}
        self._uploads: dict[UUID, Upload] = {}
        self._keys: dict[str, tuple[str, Claim]] = {}

    def add(self, claim: Claim, upload: Upload | None = None) -> Claim:
        saved = claim.model_copy(
            update={
                "claim_number": f"CLM-{1001 + len(self._claims)}",
                "documents": [upload.document] if upload else [],
                "warnings": [
                    *(self._duplicates(upload) if upload else []),
                    *self._policy_warnings(claim),
                ],
            }
        )
        self._claims[saved.id] = saved
        if upload is not None:
            self._uploads[saved.id] = upload
        return saved

    def add_once(
        self, claim: Claim, upload: Upload | None, key: str, request_hash: str
    ) -> tuple[Claim, bool]:
        if key in self._keys:
            first_hash, first = self._keys[key]
            if first_hash != request_hash:
                raise IdempotencyKeyReusedError
            return first, False
        saved = self.add(claim, upload)
        self._keys[key] = (request_hash, saved)
        return saved, True

    def _policy_warnings(self, claim: Claim) -> list[ClaimWarning]:
        return policy_warnings(claim, self._policies.get(claim.policy_number or ""))

    def _duplicates(self, upload: Upload) -> list[ClaimWarning]:
        for claim_id, earlier in self._uploads.items():
            number = self._claims[claim_id].claim_number
            if earlier.document.sha256 == upload.document.sha256 and number is not None:
                return [duplicate_warning(number)]
        return []

    def get(self, claim_id: UUID) -> Claim | None:
        return self._claims.get(claim_id)

    def list(self, limit: int, offset: int) -> tuple[list[Claim], int]:
        in_order = enumerate(self._claims.values())
        newest_first = [
            claim
            for _, claim in sorted(in_order, key=lambda p: (p[1].created_at, p[0]), reverse=True)
        ]
        return newest_first[offset : offset + limit], len(newest_first)

    def stored_file(self, claim_id: UUID) -> StoredFile | None:
        claim, upload = self._claims.get(claim_id), self._uploads.get(claim_id)
        if claim is None or claim.claim_number is None or upload is None:
            return None
        return StoredFile(claim.claim_number, upload.document.kind, upload.content)

    def document_to_read(self, claim_id: UUID) -> str | None:
        claim = self._claims.get(claim_id)
        if claim is None:
            return None
        if claim.status != ClaimStatus.RECEIVED:
            raise WrongStatusError(claim.status)
        if claim_id not in self._uploads:
            raise NoDocumentError
        return self._uploads[claim_id].text

    def save_extraction(self, claim_id: UUID, result: ExtractionResult) -> Claim | None:
        claim = self._claims.get(claim_id)
        if claim is None:
            return None
        filled = fill_claim(claim, result)
        # A claim that has not been read has no policy number, so any warning is about its file.
        warnings = [*claim.warnings, *self._policy_warnings(filled)]
        self._claims[claim_id] = filled.model_copy(update={"warnings": warnings})
        return self._claims[claim_id]


def duplicate_warning(claim_number: str) -> ClaimWarning:
    return ClaimWarning(code=WarningCode.DUPLICATE_DOCUMENT, claim_number=claim_number)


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


def first_claims_with_same_file(session: Session, claim_ids: Sequence[UUID]) -> dict[UUID, str]:
    """For each claim whose file came in before, the number of the first claim that had it."""
    mine, earlier = aliased(ClaimDocumentRow), aliased(ClaimDocumentRow)
    matches = (
        select(mine.claim_id, ClaimRow.claim_number)
        .join(earlier, earlier.sha256 == mine.sha256)
        .join(ClaimRow, ClaimRow.id == earlier.claim_id)
        .where(
            mine.claim_id.in_(claim_ids),
            earlier.claim_id != mine.claim_id,
            tuple_(earlier.created_at, earlier.id) < tuple_(mine.created_at, mine.id),
        )
        .ext(distinct_on(mine.claim_id))
        .order_by(mine.claim_id, earlier.created_at, earlier.id)
    )
    return {claim_id: number for claim_id, number in session.execute(matches)}


def to_claims(session: Session, rows: Sequence[ClaimRow]) -> list[Claim]:
    """The claims with their warnings, using two extra queries however many claims there are."""
    duplicates = first_claims_with_same_file(session, [row.id for row in rows])
    numbers = {row.policy_number for row in rows if row.policy_number is not None}
    policies = policies_by_number(session, numbers)
    claims = []
    for row in rows:
        claim = to_claim(row)
        warnings = [duplicate_warning(duplicates[row.id])] if row.id in duplicates else []
        warnings += policy_warnings(claim, policies.get(row.policy_number or ""))
        claims.append(claim.model_copy(update={"warnings": warnings}))
    return claims


def is_key_conflict(error: IntegrityError) -> bool:
    diag = getattr(error.orig, "diag", None)
    return getattr(diag, "constraint_name", None) == "pk_idempotency_keys"


def first_response(session: Session, key: str, request_hash: str) -> dict[str, Any] | None:
    """What the first request with this key got back, or None if the key is new."""
    saved = session.get(IdempotencyKeyRow, key)
    if saved is None:
        return None
    if saved.request_hash != request_hash:
        raise IdempotencyKeyReusedError
    return saved.response_body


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
            return self._add(session, claim, upload)

    def add_once(
        self, claim: Claim, upload: Upload | None, key: str, request_hash: str
    ) -> tuple[Claim, bool]:
        """Save the claim, or return the one this key already made. True means it is new."""
        try:
            with self._sessions.begin() as session:
                first = first_response(session, key, request_hash)
                if first is not None:
                    return Claim.model_validate(first), False
                saved = self._add(session, claim, upload)
                session.add(
                    IdempotencyKeyRow(
                        key=key,
                        request_hash=request_hash,
                        response_body=saved.model_dump(mode="json"),
                    )
                )
            return saved, True
        except IntegrityError as error:
            if not is_key_conflict(error):
                raise
        # The same request arrived twice at once and the other one was saved first.
        with self._sessions() as session:
            first = first_response(session, key, request_hash)
        assert first is not None
        return Claim.model_validate(first), False

    def _add(self, session: Session, claim: Claim, upload: Upload | None) -> Claim:
        row = to_row(claim)
        if upload is not None:
            row.documents = [to_document_row(upload)]
        session.add(row)
        session.flush()
        session.add(
            AuditEventRow(
                claim_id=claim.id,
                actor_kind=ActorKind.SYSTEM.value,
                action="claim_created",
                after={"status": claim.status.value},
            )
        )
        return to_claims(session, [row])[0]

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
            return to_claims(session, [row])[0]

    def decide(
        self, claim_id: UUID, request: DecisionRequest, decided_by: UUID, idempotency_key: str
    ) -> DecisionResult | None:
        """Save the decision, its payments, the new status and the history, or none of them.

        The same request sent again with the same key returns the first result.
        """
        try:
            return self._decide(claim_id, request, decided_by, idempotency_key)
        except IntegrityError as error:
            if is_key_conflict(error):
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
            first = first_response(session, idempotency_key, fingerprint)
            if first is not None:
                return DecisionResult.model_validate(first)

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
            [claim] = to_claims(session, [row])
            result = DecisionResult(claim=claim, decision=decision, payments=payments)
            session.add(
                IdempotencyKeyRow(
                    key=idempotency_key,
                    user_id=decided_by,
                    request_hash=fingerprint,
                    response_body=result.model_dump(mode="json"),
                )
            )
            return result

    def stored_file(self, claim_id: UUID) -> StoredFile | None:
        latest = (
            select(ClaimRow.claim_number, ClaimDocumentRow.kind, ClaimDocumentRow.content)
            .join(ClaimDocumentRow, ClaimDocumentRow.claim_id == ClaimRow.id)
            .where(ClaimRow.id == claim_id)
            .order_by(ClaimDocumentRow.created_at.desc())
            .limit(1)
        )
        with self._sessions() as session:
            found = session.execute(latest).one_or_none()
            if found is None:
                return None
            number, kind, content = found
            return StoredFile(number, DocumentKind(kind), content)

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
                        "model": result.model,
                        "input_tokens": sum(reply.input_tokens for reply in result.replies),
                        "output_tokens": sum(reply.output_tokens for reply in result.replies),
                    },
                )
            )
            session.flush()
            return to_claims(session, [row])[0]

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
            return to_claims(session, [row])[0] if row else None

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
            return to_claims(session, session.scalars(page).all()), total
