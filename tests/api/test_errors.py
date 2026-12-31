import re
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

import pytest
from fastapi import Header, HTTPException
from fastapi.testclient import TestClient

from claims_copilot.api.auth import current_user
from claims_copilot.api.claims import get_claim_repository, get_llm_provider
from claims_copilot.api.problems import ERRORS_URL, MAX_REQUEST_BYTES
from claims_copilot.api.review import get_assessor, get_claims
from claims_copilot.db.repositories import (
    InMemoryClaimRepository,
    NoDocumentError,
    VersionMismatchError,
)
from claims_copilot.db.session import make_engine, make_session_factory
from claims_copilot.db.users import PostgresUserStore
from claims_copilot.domain.assessments import AssessmentRunningError
from claims_copilot.domain.idempotency import IdempotencyKeyReusedError
from claims_copilot.domain.models import Claim, ClaimStatus, User, UserRole
from claims_copilot.domain.states import DecisionRefusedError, StaleProposalError, WrongStatusError
from claims_copilot.ingest.document import MAX_BYTES, Upload
from claims_copilot.llm.base import LLMError, Reply, Tool
from claims_copilot.main import create_app
from claims_copilot.web.pages import COOKIE

from .app import ADJUSTER, signed_in_app

CLAIMS_URL = "/api/v1/claims"
LOCKED_PDF = Path(__file__).parents[1] / "fixtures" / "password_protected.pdf"
UPLOAD_URL = f"{CLAIMS_URL}/upload"
ERRORS_PAGE = Path(__file__).parents[2] / "docs" / "errors.md"


VIEWER = ADJUSTER.model_copy(update={"role": UserRole.VIEWER})
ALREADY_READ, WITHOUT_DOCUMENT, READY = uuid4(), uuid4(), uuid4()


class BrokenRepository(InMemoryClaimRepository):
    def add_once(
        self,
        claim: Claim,
        upload: Upload | None,
        key: str,
        request_hash: str,
        created_by: UUID | None = None,
    ) -> tuple[Claim, bool]:
        raise IdempotencyKeyReusedError

    def document_to_read(self, claim_id: UUID) -> str | None:
        if claim_id == ALREADY_READ:
            raise WrongStatusError(ClaimStatus.EXTRACTED)
        if claim_id == WITHOUT_DOCUMENT:
            raise NoDocumentError
        return "A pipe burst."

    def get(self, claim_id: UUID) -> Claim | None:
        raise RuntimeError("secret detail")


class BrokenDesk:
    def decide_once(self, claim_id: UUID, *_: object) -> None:
        raise StaleProposalError(2) if claim_id == READY else DecisionRefusedError("Why?")

    def correct(self, *_: object) -> None:
        raise VersionMismatchError(4)


class BusyAssessor:
    @property
    def assessments(self) -> "BusyAssessor":
        return self

    def start(self, _: UUID) -> None:
        raise AssessmentRunningError


class BrokenProvider:
    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        raise LLMError("secret detail")


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = signed_in_app()
    app.state.engine = make_engine("postgresql+psycopg://claims@127.0.0.1:1/claims")
    app.dependency_overrides[get_claim_repository] = BrokenRepository
    app.dependency_overrides[get_llm_provider] = BrokenProvider
    app.dependency_overrides[get_claims] = BrokenDesk
    app.dependency_overrides[get_assessor] = BusyAssessor
    app.dependency_overrides[current_user] = sent_user
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def sent_user(x_test_user: Annotated[str | None, Header()] = None) -> User:
    if x_test_user == "nobody":
        raise HTTPException(401)
    return VIEWER if x_test_user == "viewer" else ADJUSTER


def sent_file(content: bytes) -> dict[str, Any]:
    return {"files": {"file": ("claim.pdf", content)}}


DECISION: dict[str, Any] = {
    "json": {"action": "approve", "proposal_version": 1},
    "headers": {"Idempotency-Key": "k"},
}
ERRORS: dict[str, tuple[int, str, str, dict[str, Any]]] = {
    "bad_request": (
        400,
        "POST",
        CLAIMS_URL,
        {"content": b'{"a": "\xff"}', "headers": {"Content-Type": "application/json"}},
    ),
    "unauthorized": (401, "GET", CLAIMS_URL, {"headers": {"X-Test-User": "nobody"}}),
    "forbidden": (
        403,
        "POST",
        UPLOAD_URL,
        {**sent_file(b"A pipe burst."), "headers": {"X-Test-User": "viewer"}},
    ),
    "not_found": (404, "GET", "/nothing-here", {}),
    "method_not_allowed": (405, "DELETE", f"{CLAIMS_URL}/{uuid4()}", {}),
    "wrong_status": (409, "POST", f"{CLAIMS_URL}/{ALREADY_READ}/extraction", {}),
    "no_document": (409, "POST", f"{CLAIMS_URL}/{WITHOUT_DOCUMENT}/extraction", {}),
    "stale_proposal": (409, "POST", f"{CLAIMS_URL}/{READY}/decision", DECISION),
    "already_running": (409, "POST", f"{CLAIMS_URL}/{READY}/assessments", {}),
    "version_mismatch": (
        412,
        "PATCH",
        f"{CLAIMS_URL}/{READY}/fields",
        {"json": {"reason": "Typo"}, "headers": {"If-Match": '"3"'}},
    ),
    "request_too_large": (413, "POST", UPLOAD_URL, sent_file(b"a" * (MAX_REQUEST_BYTES + 1))),
    "document_too_large": (413, "POST", UPLOAD_URL, sent_file(b"a" * (MAX_BYTES + 1))),
    "document_wrong_type": (415, "POST", UPLOAD_URL, sent_file(b"\x89PNG\r\n\x1a\n\x00")),
    "document_unreadable": (422, "POST", UPLOAD_URL, sent_file(b"%PDF-1.7 broken")),
    "document_locked": (422, "POST", UPLOAD_URL, sent_file(LOCKED_PDF.read_bytes())),
    "document_no_text": (422, "POST", UPLOAD_URL, sent_file(b"")),
    "idempotency_key_reused": (
        422,
        "POST",
        UPLOAD_URL,
        {**sent_file(b"A pipe burst."), "headers": {"Idempotency-Key": "used"}},
    ),
    "decision_refused": (422, "POST", f"{CLAIMS_URL}/{ALREADY_READ}/decision", DECISION),
    "validation_error": (422, "POST", CLAIMS_URL, {"json": {}}),
    "internal_server_error": (500, "GET", f"{CLAIMS_URL}/{uuid4()}", {}),
    "service_unavailable": (503, "GET", "/health", {}),
    "ai_unavailable": (503, "POST", f"{CLAIMS_URL}/{READY}/extraction", {}),
}


@pytest.mark.parametrize("code", ERRORS)
def test_every_error_has_the_same_shape(client: TestClient, code: str) -> None:
    status, method, url, options = ERRORS[code]

    response = client.request(method, url, **options)

    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["code"] == code
    assert body["type"] == f"{ERRORS_URL}#{code}"
    assert "secret detail" not in response.text


def test_lost_database_is_explained_in_a_page_and_in_json() -> None:
    app = create_app()
    app.state.user_store = PostgresUserStore(
        make_session_factory(make_engine("postgresql+psycopg://claims@127.0.0.1:1/claims"))
    )
    client = TestClient(app, raise_server_exceptions=False, cookies={COOKIE: "a-key"})

    page = client.get("/claims", headers={"Accept": "text/html"})
    answer = client.get(CLAIMS_URL, headers={"Authorization": "Bearer a-key"})

    assert (page.status_code, answer.status_code) == (503, 503)
    assert "The database cannot be reached." in page.text
    assert page.headers["content-type"].startswith("text/html")
    assert answer.json()["code"] == "service_unavailable"


def test_errors_page_explains_every_error() -> None:
    headings = re.findall(r"^## (.+)$", ERRORS_PAGE.read_text(encoding="utf-8"), re.MULTILINE)

    assert headings == list(ERRORS)
