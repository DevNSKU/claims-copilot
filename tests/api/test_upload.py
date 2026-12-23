import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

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


def upload(
    client: TestClient, content: bytes, name: str = "claim.pdf", key: str | None = None
) -> Any:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(UPLOAD_URL, files={"file": (name, content)}, headers=headers)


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


def test_download_returns_the_exact_file(client: TestClient) -> None:
    claim = upload(client, PDF, "../evil.html").json()

    response = client.get(f"{CLAIMS_URL}/{claim['id']}/document")

    assert response.status_code == 200
    assert response.content == PDF
    assert response.headers["content-type"] == "application/pdf"
    name = f"{claim['claim_number']}.pdf"
    assert response.headers["content-disposition"] == f'attachment; filename="{name}"'
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


def test_web_page_sent_as_a_claim_downloads_as_plain_text(client: TestClient) -> None:
    page = b"<script>alert(1)</script>"
    claim = upload(client, page, "letter.html").json()

    response = client.get(f"{CLAIMS_URL}/{claim['id']}/document")

    assert response.content == page
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.headers["content-disposition"].endswith('.txt"')


def test_download_without_a_document_is_not_found(client: TestClient) -> None:
    response = client.get(f"{CLAIMS_URL}/{uuid4()}/document")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_same_file_again_is_accepted_with_a_warning(client: TestClient) -> None:
    first = upload(client, PDF).json()
    second = upload(client, PDF, "another-name.pdf")

    assert first["warnings"] == []
    assert second.status_code == 201
    assert second.json()["warnings"] == [
        {"code": "duplicate_document", "claim_number": first["claim_number"]}
    ]


def test_retry_with_the_same_key_returns_the_first_claim(client: TestClient) -> None:
    first = upload(client, PDF, key="k1")
    retry = upload(client, PDF, key="k1")

    assert (first.status_code, retry.status_code) == (201, 200)
    assert retry.json() == first.json()
    assert retry.json()["warnings"] == []
    assert retry.headers["location"] == first.headers["location"]
    assert client.get(CLAIMS_URL).json()["total"] == 1


@pytest.mark.parametrize(("content", "name"), [(b"Another letter.", "claim.pdf"), (PDF, "b.pdf")])
def test_same_key_with_another_file_is_refused(
    client: TestClient, content: bytes, name: str
) -> None:
    upload(client, PDF, key="k1")

    refused = upload(client, content, name, key="k1")

    assert refused.status_code == 422
    assert refused.json()["code"] == "idempotency_key_reused"
    assert client.get(CLAIMS_URL).json()["total"] == 1


def test_refused_file_does_not_use_up_the_key(client: TestClient) -> None:
    assert upload(client, b"%PDF-1.7 broken", key="k1").status_code == 422
    assert upload(client, PDF, key="k1").status_code == 201


@pytest.mark.parametrize("key", ["", "two words", "k" * 201])
def test_key_must_be_sensible(client: TestClient, key: str) -> None:
    response = upload(client, PDF, key=key)

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"].lower() == "idempotency-key"
    assert client.get(CLAIMS_URL).json()["total"] == 0


def test_typed_in_claim_can_be_retried_too(client: TestClient) -> None:
    body = {
        "policy_number": "POL-12345678",
        "claimant_name": "Jordan Rivera",
        "loss_date": "2026-12-01",
        "reported_amount": "12500.50",
        "description": "A pipe burst.",
        "payees": [{"name": "Jordan Rivera", "role": "insured", "share_percent": "100"}],
    }
    headers = {"Idempotency-Key": "k1"}

    first = client.post(CLAIMS_URL, json=body, headers=headers)
    retry = client.post(CLAIMS_URL, json=body, headers=headers)
    changed = client.post(CLAIMS_URL, json=body | {"reported_amount": "9"}, headers=headers)

    assert (first.status_code, retry.status_code, changed.status_code) == (201, 200, 422)
    assert retry.json() == first.json()
