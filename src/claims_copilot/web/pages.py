"""The web pages for adjusters. They use the same functions as the API."""

from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from claims_copilot.api.auth import get_user_store
from claims_copilot.api.claims import FILE_TYPES
from claims_copilot.api.problems import MAX_REQUEST_BYTES
from claims_copilot.api.review import Assessments, Claims, get_assessor
from claims_copilot.assess.service import Assessor
from claims_copilot.db.repositories import VersionMismatchError
from claims_copilot.db.users import UserStore
from claims_copilot.domain.assessments import AssessmentRunningError
from claims_copilot.domain.idempotency import IdempotencyKeyReusedError
from claims_copilot.domain.models import (
    Claim,
    ClaimChanges,
    ClaimStatus,
    DecisionAction,
    DecisionRequest,
    PayeeRole,
    User,
    UserRole,
)
from claims_copilot.domain.states import (
    DecisionRefusedError,
    InvalidTransitionError,
    StaleProposalError,
    WrongStatusError,
)
from claims_copilot.ingest.document import MAX_BYTES, DocumentError, read_upload

COOKIE = "claims_key"
PAGE_SIZE = 20
SHOWN_ERRORS = (
    AssessmentRunningError,
    DecisionRefusedError,
    DocumentError,
    IdempotencyKeyReusedError,
    InvalidTransitionError,
    StaleProposalError,
    VersionMismatchError,
    WrongStatusError,
)
WARNING_TEXT = {
    "duplicate_document": "The same file came in before, with claim",
    "policy_not_found": "No policy has this number.",
    "policy_not_active": "The policy was not active on the day of the loss.",
}

templates = Jinja2Templates(Path(__file__).parent / "templates")
templates.env.filters["money"] = lambda value: "" if value is None else f"${value:,.2f}"
templates.env.filters["words"] = lambda value: str(value).replace("_", " ").capitalize()
templates.env.filters["when"] = lambda value: value.strftime("%Y-%m-%d %H:%M UTC")


class SignInNeeded(Exception):
    pass


def same_site(request: Request) -> None:
    """Refuse a form that another web page sent with the user's cookie."""
    origin = request.headers.get("origin")
    if request.method == "POST" and origin and urlsplit(origin).netloc != request.url.netloc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This form came from another site.")


router = APIRouter(
    include_in_schema=False, max_body_size=MAX_REQUEST_BYTES, dependencies=[Depends(same_site)]
)
Users = Annotated[UserStore, Depends(get_user_store)]


def page_user(request: Request, users: Users) -> User:
    key = request.cookies.get(COOKIE)
    user = users.by_key(key) if key else None
    if user is None:
        raise SignInNeeded
    return user


def page_adjuster(user: Annotated[User, Depends(page_user)]) -> User:
    if user.role != UserRole.ADJUSTER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an adjuster can do this.")
    return user


def page_admin(user: Annotated[User, Depends(page_user)]) -> User:
    if user.role != UserRole.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can do this.")
    return user


PageUser = Annotated[User, Depends(page_user)]
PageAdmin = Annotated[User, Depends(page_admin)]
PageAdjuster = Annotated[User, Depends(page_adjuster)]


def go_to(url: str) -> RedirectResponse:
    return RedirectResponse(url, status.HTTP_303_SEE_OTHER)


async def ask_to_sign_in(request: Request, exc: Exception) -> Response:
    return go_to("/login")


@router.get("/")
def home() -> Response:
    return go_to("/claims")


@router.get("/login")
def login_page(request: Request) -> Response:
    return templates.TemplateResponse(request, "login.html", {"error": None})


@router.post("/login")
def login(request: Request, users: Users, key: Annotated[str, Form(max_length=200)]) -> Response:
    if users.by_key(key.strip()) is None:
        context = {"error": "This key is not valid."}
        return templates.TemplateResponse(request, "login.html", context, status_code=401)
    response = go_to("/claims")
    response.set_cookie(
        COOKIE,
        key.strip(),
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        max_age=8 * 60 * 60,
    )
    return response


@router.post("/logout")
def logout() -> Response:
    response = go_to("/login")
    response.delete_cookie(COOKIE)
    return response


def queue_page(
    request: Request,
    claims: Claims,
    user: User,
    chosen: ClaimStatus | None = None,
    q: str = "",
    offset: int = 0,
    error: str | None = None,
) -> Response:
    items, total = claims.list(PAGE_SIZE, offset, chosen, q.strip() or None)
    context = {
        "user": user,
        "claims": items,
        "total": total,
        "offset": offset,
        "page_size": PAGE_SIZE,
        "summary": claims.summary(),
        "chosen": chosen,
        "q": q,
        "error": error,
    }
    return templates.TemplateResponse(
        request, "queue.html", context, status_code=422 if error else 200
    )


@router.get("/claims")
def queue(
    request: Request,
    claims: Claims,
    user: PageUser,
    claim_status: Annotated[ClaimStatus | None, Query(alias="status")] = None,
    q: Annotated[str, Query(max_length=50)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Response:
    return queue_page(request, claims, user, claim_status, q, offset)


@router.post("/claims")
def upload(request: Request, claims: Claims, user: PageAdjuster, file: UploadFile) -> Response:
    try:
        checked = read_upload(file.filename, file.file.read(MAX_BYTES + 1))
    except DocumentError as error:
        return queue_page(request, claims, user, error=str(error))
    claim = claims.add(Claim(), checked, user.id)
    return go_to(f"/claims/{claim.id}")


def claim_page(
    request: Request,
    claim_id: UUID,
    claims: Claims,
    assessments: Assessments,
    user: User,
    error: str | None = None,
    typed_details: dict[str, str] | None = None,
    typed_decision: dict[str, Any] | None = None,
) -> Response:
    """After a mistake in a form, the typed values are shown again instead of the saved ones."""
    claim = claims.get(claim_id)
    if claim is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This claim was not found.")
    proposal = assessments.latest_proposal(claim_id)
    # Corrected details make the last proposal out of date.
    shown = None if claim.status in (ClaimStatus.RECEIVED, ClaimStatus.EXTRACTED) else proposal
    context = {
        "user": user,
        "claim": claim,
        "proposal": shown,
        "assessment": assessments.latest(claim_id),
        "payments": claims.payments(claim_id),
        "history": claims.history(claim_id),
        "cost": assessments.cost(claim_id),
        "roles": list(PayeeRole),
        "warning_text": WARNING_TEXT,
        "key": str(uuid4()),
        "can_edit": user.role == UserRole.ADJUSTER
        and claim.status not in (ClaimStatus.PAID, ClaimStatus.REJECTED),
        "error": error,
        "typed_details": typed_details or {},
        "typed_decision": typed_decision or {},
    }
    return templates.TemplateResponse(
        request, "claim.html", context, status_code=422 if error else 200
    )


@router.get("/claims/{claim_id}")
def show_claim(
    request: Request, claim_id: UUID, claims: Claims, assessments: Assessments, user: PageUser
) -> Response:
    return claim_page(request, claim_id, claims, assessments, user)


@router.get("/claims/{claim_id}/document")
def document(claim_id: UUID, claims: Claims, user: PageUser) -> Response:
    file = claims.stored_file(claim_id)
    if file is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This claim has no document.")
    media_type, extension = FILE_TYPES[file.kind]
    name = f'attachment; filename="{file.claim_number}.{extension}"'
    return Response(file.content, media_type=media_type, headers={"Content-Disposition": name})


@router.post("/claims/{claim_id}/assess")
def assess(
    request: Request,
    claim_id: UUID,
    background: BackgroundTasks,
    user: PageAdjuster,
    assessor: Annotated[Assessor, Depends(get_assessor)],
) -> Response:
    try:
        assessment = assessor.assessments.start(claim_id)
    except SHOWN_ERRORS as error:
        return claim_page(
            request, claim_id, assessor.claims, assessor.assessments, user, str(error)
        )
    if assessment is not None:
        background.add_task(assessor.run, assessment)
    return go_to(f"/claims/{claim_id}")


@router.post("/claims/{claim_id}/correct")
async def correct(
    request: Request, claim_id: UUID, claims: Claims, assessments: Assessments, user: PageAdjuster
) -> Response:
    form = await request.form()
    values: dict[str, Any] = {
        name: str(form[name]).strip()
        for name in (
            "policy_number",
            "claimant_name",
            "loss_date",
            "reported_amount",
            "description",
            "reason",
        )
        if str(form.get(name, "")).strip()
    }
    names = [line.strip() for line in str(form.get("payees", "")).splitlines() if line.strip()]
    claim = claims.get(claim_id)
    if claim is not None and names and names != [payee.name for payee in claim.payees]:
        share = "100" if len(names) == 1 else None
        values["payees"] = [{"name": name, "share_percent": share} for name in names]
    try:
        version = int(str(form.get("version", "0")))
        claims.correct(claim_id, ClaimChanges.model_validate(values), version, user.id)
    except ValidationError as error:
        typed = {name: str(value) for name, value in form.items()}
        return claim_page(request, claim_id, claims, assessments, user, plain(error), typed)
    except (*SHOWN_ERRORS, ValueError) as error:
        return claim_page(request, claim_id, claims, assessments, user, str(error))
    return go_to(f"/claims/{claim_id}")


@router.post("/claims/{claim_id}/decide")
async def decide(
    request: Request, claim_id: UUID, claims: Claims, assessments: Assessments, user: PageAdjuster
) -> Response:
    form = await request.form()
    typed = {
        "roles": form.getlist("role"),
        "shares": form.getlist("share"),
        "reason": form.get("reason", ""),
    }
    try:
        decision = read_decision(form)
        claims.decide(claim_id, decision, user.id, str(form.get("key", "")) or str(uuid4()))
    except (ValidationError, DecisionRefusedError) as error:
        message = plain(error) if isinstance(error, ValidationError) else str(error)
        return claim_page(
            request, claim_id, claims, assessments, user, message, typed_decision=typed
        )
    except SHOWN_ERRORS as error:
        return claim_page(request, claim_id, claims, assessments, user, str(error))
    return go_to(f"/claims/{claim_id}")


def read_decision(form: Any) -> DecisionRequest:
    action = str(form.get("action", ""))
    split = None
    if action == DecisionAction.APPROVE:
        rows = zip(form.getlist("payee"), form.getlist("role"), form.getlist("share"), strict=False)
        split = [
            {"name": name, "role": role or None, "share_percent": share.strip()}
            for name, role, share in rows
            if not is_zero(share)
        ]
    return DecisionRequest.model_validate(
        {
            "action": action,
            "proposal_version": form.get("proposal_version"),
            "split": split,
            "reason": str(form.get("reason", "")).strip() or None,
        }
    )


def is_zero(share: str) -> bool:
    try:
        return not share.strip() or Decimal(share.strip()) == 0
    except InvalidOperation:
        return False


def plain(error: ValidationError) -> str:
    """The first problem in words, such as "Loss date: loss date cannot be in the future"."""
    first = error.errors()[0]
    names = [part for part in first["loc"] if not isinstance(part, int)]
    name = names[-1].replace("_", " ").capitalize() if names else ""
    message = first["msg"].removeprefix("Value error, ")
    if name and message.startswith("Input should be "):
        return f"{name} must be {message.removeprefix('Input should be ')}"
    return f"{name}: {message}" if name else message.capitalize()


def error_page(request: Request, status_code: int, detail: str) -> Response:
    return templates.TemplateResponse(
        request, "error.html", {"error": detail}, status_code=status_code
    )
