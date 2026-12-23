import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from claims_copilot.api.claims import get_claim_repository
from claims_copilot.db.repositories import InMemoryClaimRepository
from claims_copilot.main import create_app

ROOT = Path(__file__).parents[2]
CLAIMS_URL = "/api/v1/claims"
UPLOAD_URL = f"{CLAIMS_URL}/upload"
PDF = (ROOT / "data/claims/claim-002.pdf").read_bytes()


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app()
    repository = InMemoryClaimRepository()
    app.dependency_overrides[get_claim_repository] = lambda: repository
    with TestClient(app) as test_client:
        yield test_client


def upload(client: TestClient, content: bytes, name: str = "claim.pdf") -> Any:
    return client.post(UPLOAD_URL, files={"file": (name, content)})


def test_upload_starts_a_claim_with_empty_details(client: TestClient) -> None:
    created = upload(client, PDF)

    assert created.status_code == 201
    claim = created.json()
    assert created.headers["location"] == f"{CLAIMS_URL}/{claim['id']}"
    assert claim["status"] == "RECEIVED"
    assert claim["policy_number"] is None
    assert claim["reported_amount"] is None
    assert claim["payees"] == []
    document = claim["documents"][0]
    assert document["filename"] == "claim.pdf"
    assert document["kind"] == "pdf"
    assert document["size_bytes"] == len(PDF)
    assert document["sha256"] == hashlib.sha256(PDF).hexdigest()
    assert client.get(created.headers["location"]).json() == claim


def test_the_content_decides_the_kind_not_the_name(client: TestClient) -> None:
    assert upload(client, b"A pipe burst.").json()["documents"][0]["kind"] == "text"


def test_refused_file_makes_no_claim(client: TestClient) -> None:
    assert upload(client, b"%PDF-1.7 broken").status_code == 422
    assert client.get(CLAIMS_URL).json()["total"] == 0


def test_missing_file_is_refused(client: TestClient) -> None:
    response = client.post(UPLOAD_URL)

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "file"


def test_huge_request_without_an_announced_size_is_refused(client: TestClient) -> None:
    def parts() -> Iterator[bytes]:
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\n'
        for _ in range(6):
            yield b"a" * 1024 * 1024
        yield b"\r\n--x--\r\n"

    headers = {"Content-Type": "multipart/form-data; boundary=x"}

    response = client.post(UPLOAD_URL, content=parts(), headers=headers)

    assert response.status_code == 413
    assert response.json()["code"] == "request_too_large"
