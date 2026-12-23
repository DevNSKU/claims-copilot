from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from claims_copilot.api.claims import get_claim_repository
from claims_copilot.db.repositories import InMemoryClaimRepository
from claims_copilot.main import create_app

CLAIMS_URL = "/api/v1/claims"


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app()
    repository = InMemoryClaimRepository()
    app.dependency_overrides[get_claim_repository] = lambda: repository
    with TestClient(app) as test_client:
        yield test_client


def claim_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "policy_number": "POL-12345678",
        "claimant_name": "Jordan Rivera",
        "loss_date": (date.today() - timedelta(days=3)).isoformat(),
        "reported_amount": "12500",
        "description": "Water damage to kitchen floor after a pipe burst.",
        "payees": [
            {"name": "Jordan Rivera", "role": "insured", "share_percent": "70"},
            {"name": "First Bank", "role": "mortgagee", "share_percent": "30"},
        ],
    }
    body.update(overrides)
    return body


def test_create_then_get_claim(client: TestClient) -> None:
    created = client.post(CLAIMS_URL, json=claim_body())

    assert created.status_code == 201
    claim = created.json()
    assert created.headers["location"] == f"{CLAIMS_URL}/{claim['id']}"
    assert claim["status"] == "RECEIVED"
    assert claim["claim_number"] == "CLM-1001"
    assert claim["version"] == 1
    assert claim["currency"] == "USD"
    assert claim["updated_at"] == claim["created_at"]
    assert claim["reported_amount"] == "12500.00"
    assert claim["payees"][0]["share_percent"] == "70.00"

    fetched = client.get(created.headers["location"])
    assert fetched.status_code == 200
    assert fetched.json() == claim


def test_unknown_claim_returns_404_problem(client: TestClient) -> None:
    response = client.get(f"{CLAIMS_URL}/{uuid4()}")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    problem = response.json()
    assert problem["status"] == 404
    assert problem["code"] == "not_found"
    assert problem["instance"].startswith(CLAIMS_URL)


def test_invalid_body_returns_422_problem_with_field_errors(client: TestClient) -> None:
    body = claim_body(
        reported_amount="-5",
        payees=[{"name": "Jordan Rivera", "role": "insured", "share_percent": "90"}],
    )
    response = client.post(CLAIMS_URL, json=body)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    problem = response.json()
    assert problem["code"] == "validation_error"
    fields = {error["field"]: error["message"] for error in problem["errors"]}
    assert "reported_amount" in fields
    assert fields["payees"] == "payee shares must add up to 100, got 90"


@pytest.mark.parametrize("extra", [{"claim_number": "CLM-1"}, {"version": 5}, {"currency": "EUR"}])
def test_client_cannot_set_number_version_or_other_currency(
    client: TestClient, extra: dict[str, Any]
) -> None:
    response = client.post(CLAIMS_URL, json=claim_body(**extra))

    assert response.status_code == 422
    assert [error["field"] for error in response.json()["errors"]] == list(extra)


def test_malformed_claim_id_returns_422_problem(client: TestClient) -> None:
    response = client.get(f"{CLAIMS_URL}/not-a-uuid")

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "claim_id"


def test_list_is_paginated_newest_first(client: TestClient) -> None:
    names = [f"Claimant {n}" for n in range(5)]
    for name in names:
        client.post(CLAIMS_URL, json=claim_body(claimant_name=name))

    response = client.get(CLAIMS_URL, params={"limit": 2, "offset": 1})

    assert response.status_code == 200
    page = response.json()
    assert page["total"] == 5
    assert page["limit"] == 2
    assert page["offset"] == 1
    assert [item["claimant_name"] for item in page["items"]] == ["Claimant 3", "Claimant 2"]


def test_list_defaults_to_20(client: TestClient) -> None:
    page = client.get(CLAIMS_URL).json()
    assert page == {"items": [], "total": 0, "limit": 20, "offset": 0}


@pytest.mark.parametrize("params", [{"limit": 101}, {"limit": 0}, {"offset": -1}])
def test_list_rejects_out_of_range_paging(client: TestClient, params: dict[str, int]) -> None:
    response = client.get(CLAIMS_URL, params=params)
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"


def test_each_test_starts_with_an_empty_store(client: TestClient) -> None:
    assert client.get(CLAIMS_URL).json()["total"] == 0
