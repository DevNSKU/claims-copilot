"""RFC 9457 problem details: one error shape for every API error."""

import logging
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

from claims_copilot.db.repositories import NoDocumentError, VersionMismatchError
from claims_copilot.domain.assessments import AssessmentRunningError
from claims_copilot.domain.idempotency import IdempotencyKeyReusedError
from claims_copilot.domain.states import (
    DecisionRefusedError,
    InvalidTransitionError,
    StaleProposalError,
    WrongStatusError,
)
from claims_copilot.ingest.document import MAX_BYTES, DocumentError, DocumentProblem
from claims_copilot.llm.base import LLMError, LLMSetupError

logger = logging.getLogger(__name__)

ERRORS_URL = "https://github.com/DevNSKU/claims-copilot/blob/main/docs/errors.md"
DOCUMENT_STATUS = {
    DocumentProblem.TOO_LARGE: 413,
    DocumentProblem.WRONG_TYPE: 415,
    DocumentProblem.UNREADABLE: 422,
    DocumentProblem.LOCKED: 422,
    DocumentProblem.NO_TEXT: 422,
}
FORM_OVERHEAD_BYTES = 16 * 1024
MAX_REQUEST_BYTES = MAX_BYTES + FORM_OVERHEAD_BYTES
PROBLEM_JSON = "application/problem+json"


def wants_page(request: Request) -> bool:
    """A person in a browser gets a page. Programs and /api addresses get JSON."""
    is_api = request.url.path.startswith("/api/")
    return not is_api and "text/html" in request.headers.get("accept", "")


def problem(
    request: Request,
    status: int,
    code: str,
    detail: str,
    extra: dict[str, Any] | None = None,
) -> Response:
    if wants_page(request):
        page: Response = request.app.state.error_page(request, status, detail)
        return page
    body: dict[str, Any] = {
        "type": f"{ERRORS_URL}#{code}",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        "code": code,
    }
    if extra:
        body.update(extra)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


def request_too_large(request: Request) -> Response:
    return problem(
        request,
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        "request_too_large",
        f"The request is too large. A file can be up to {MAX_BYTES // 1024**2} MB.",
    )


async def refuse_large_requests(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Refuse by the announced size, because FastAPI's own limit answers in plain text."""
    announced = request.headers.get("content-length", "")
    if announced.isdecimal() and int(announced) > MAX_REQUEST_BYTES:
        return request_too_large(request)
    return await call_next(request)


def field_path(loc: tuple[int | str, ...]) -> str:
    parts = [part for part in loc if part not in ("body", "query", "path", "header")]
    path = ""
    for part in parts:
        path += f"[{part}]" if isinstance(part, int) else (f".{part}" if path else str(part))
    return path


def clean_message(message: str) -> str:
    return message.removeprefix("Value error, ")


async def handle_http_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    if exc.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE:
        return request_too_large(request)
    code = HTTPStatus(exc.status_code).name.lower()
    response = problem(request, exc.status_code, code, str(exc.detail))
    response.headers.update(exc.headers or {})
    return response


async def handle_validation_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    errors = [
        {"field": field_path(tuple(err["loc"])), "message": clean_message(err["msg"])}
        for err in exc.errors()
    ]
    return problem(
        request,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "validation_error",
        "The request has invalid values.",
        {"errors": errors},
    )


async def handle_document_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, DocumentError)
    code = f"document_{exc.problem.value}"
    return problem(request, DOCUMENT_STATUS[exc.problem], code, str(exc))


async def handle_wrong_status(request: Request, exc: Exception) -> Response:
    return problem(request, HTTPStatus.CONFLICT, "wrong_status", str(exc))


async def handle_stale_proposal(request: Request, exc: Exception) -> Response:
    return problem(request, HTTPStatus.CONFLICT, "stale_proposal", str(exc))


async def handle_running(request: Request, exc: Exception) -> Response:
    return problem(request, HTTPStatus.CONFLICT, "already_running", str(exc))


async def handle_version_mismatch(request: Request, exc: Exception) -> Response:
    return problem(request, HTTPStatus.PRECONDITION_FAILED, "version_mismatch", str(exc))


async def handle_refused_decision(request: Request, exc: Exception) -> Response:
    return problem(request, HTTPStatus.UNPROCESSABLE_ENTITY, "decision_refused", str(exc))


async def handle_no_document(request: Request, exc: Exception) -> Response:
    return problem(request, HTTPStatus.CONFLICT, "no_document", str(exc))


async def handle_key_reused(request: Request, exc: Exception) -> Response:
    return problem(request, HTTPStatus.UNPROCESSABLE_ENTITY, "idempotency_key_reused", str(exc))


async def handle_llm_error(request: Request, exc: Exception) -> Response:
    logger.error("The AI could not be used: %s", exc)
    detail = str(exc) if isinstance(exc, LLMSetupError) else "Please try again later."
    return problem(
        request,
        HTTPStatus.SERVICE_UNAVAILABLE,
        "ai_unavailable",
        f"The AI could not be used. The claim has not changed. {detail}",
    )


async def handle_no_database(request: Request, exc: Exception) -> Response:
    logger.error("The database could not be used: %s", type(exc).__name__)
    return problem(
        request,
        HTTPStatus.SERVICE_UNAVAILABLE,
        "service_unavailable",
        "The database cannot be reached. Please try again in a minute.",
    )


async def handle_unexpected_error(request: Request, exc: Exception) -> Response:
    return problem(
        request,
        HTTPStatus.INTERNAL_SERVER_ERROR,
        "internal_server_error",
        "Something went wrong. Please try again later.",
    )


def add_problem_handlers(app: FastAPI) -> None:
    app.middleware("http")(refuse_large_requests)
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(DocumentError, handle_document_error)
    app.add_exception_handler(WrongStatusError, handle_wrong_status)
    app.add_exception_handler(InvalidTransitionError, handle_wrong_status)
    app.add_exception_handler(StaleProposalError, handle_stale_proposal)
    app.add_exception_handler(AssessmentRunningError, handle_running)
    app.add_exception_handler(VersionMismatchError, handle_version_mismatch)
    app.add_exception_handler(DecisionRefusedError, handle_refused_decision)
    app.add_exception_handler(NoDocumentError, handle_no_document)
    app.add_exception_handler(IdempotencyKeyReusedError, handle_key_reused)
    app.add_exception_handler(LLMError, handle_llm_error)
    app.add_exception_handler(OperationalError, handle_no_database)
    app.add_exception_handler(Exception, handle_unexpected_error)
