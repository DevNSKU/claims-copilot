import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from claims_copilot.api.claims import get_claim_repository
from claims_copilot.api.problems import ERRORS_URL
from claims_copilot.db.repositories import InMemoryClaimRepository
from claims_copilot.db.session import make_engine
from claims_copilot.domain.models import Claim
from claims_copilot.main import create_app

CLAIMS_URL = "/api/v1/claims"
ERRORS_PAGE = Path(__file__).parents[2] / "docs" / "errors.md"


class BrokenRepository(InMemoryClaimRepository):
    def get(self, claim_id: UUID) -> Claim | None:
        raise RuntimeError("secret detail")


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app()
    app.state.engine = make_engine("postgresql+psycopg://claims:claims@127.0.0.1:1/claims")
    app.dependency_overrides[get_claim_repository] = BrokenRepository
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


ERRORS: dict[str, tuple[int, str, str, dict[str, Any]]] = {
    "bad_request": (
        400,
        "POST",
        CLAIMS_URL,
        {"content": b'{"a": "\xff"}', "headers": {"Content-Type": "application/json"}},
    ),
    "not_found": (404, "GET", "/nothing-here", {}),
    "method_not_allowed": (405, "DELETE", f"{CLAIMS_URL}/{uuid4()}", {}),
    "validation_error": (422, "POST", CLAIMS_URL, {"json": {}}),
    "internal_server_error": (500, "GET", f"{CLAIMS_URL}/{uuid4()}", {}),
    "service_unavailable": (503, "GET", "/health", {}),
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


def test_errors_page_explains_every_error() -> None:
    headings = re.findall(r"^## (.+)$", ERRORS_PAGE.read_text(encoding="utf-8"), re.MULTILINE)

    assert headings == list(ERRORS)
