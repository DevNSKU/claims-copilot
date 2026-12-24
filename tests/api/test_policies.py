from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from claims_copilot.api.claims import get_claim_repository, get_llm_provider
from claims_copilot.api.policies import get_policy_repository
from claims_copilot.db.policies import InMemoryPolicyRepository
from claims_copilot.db.repositories import InMemoryClaimRepository
from claims_copilot.domain.policies import Policy
from claims_copilot.llm.demo import DemoProvider
from claims_copilot.logs import JsonFormatter

from .app import signed_in_app

POLICY = Policy(
    policy_number="POL-20481937",
    form_code="HO-DEMO",
    insured_name="Jordan Rivera",
    mortgagee_name="Example Bank",
    coverage_limit=Decimal("100000"),
    deductible=Decimal("1000"),
    start_date=date(2026, 1, 1),
    end_date=date(2026, 6, 1),
)
LETTER = """From: jordan.rivera@example.com
Date: 2026-12-02
Subject: Insurance claim {number}

Hello,

A pipe burst on 2026-{day}. The total cost of the damage is $900.00. Please make the payment to me.

Thank you,
Jordan Rivera
"""


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = signed_in_app()
    claims = InMemoryClaimRepository([POLICY])
    app.dependency_overrides[get_claim_repository] = lambda: claims
    app.dependency_overrides[get_policy_repository] = lambda: InMemoryPolicyRepository([POLICY])
    app.dependency_overrides[get_llm_provider] = DemoProvider
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize("number", ["POL-20481937", "POL-00000000"])
def test_policy_number_stays_out_of_the_logs(
    client: TestClient, caplog: pytest.LogCaptureFixture, number: str
) -> None:
    with caplog.at_level("INFO", logger="claims_copilot"):
        client.get(f"/api/v1/policies/{number}")

    lines = [JsonFormatter().format(record) for record in caplog.records]
    assert any("/api/v1/policies/{policy_number}" in line for line in lines)
    assert not any(number in line for line in lines)


def test_policy_is_found_by_its_number(client: TestClient) -> None:
    response = client.get("/api/v1/policies/POL-20481937")

    assert response.status_code == 200
    assert response.json() == {
        "policy_number": "POL-20481937",
        "form_code": "HO-DEMO",
        "insured_name": "Jordan Rivera",
        "mortgagee_name": "Example Bank",
        "coverage_limit": "100000.00",
        "deductible": "1000.00",
        "currency": "USD",
        "start_date": "2026-01-01",
        "end_date": "2026-06-01",
    }


@pytest.mark.parametrize(
    ("number", "status", "code"),
    [("POL-99999999", 404, "not_found"), ("jordan", 422, "validation_error")],
)
def test_unknown_and_malformed_numbers(
    client: TestClient, number: str, status: int, code: str
) -> None:
    response = client.get(f"/api/v1/policies/{number}")

    assert (response.status_code, response.json()["code"]) == (status, code)


@pytest.mark.parametrize(
    ("number", "day", "codes"),
    [
        ("POL-20481937", "05-31", []),
        ("POL-20481937", "06-01", ["policy_not_active"]),
        ("POL-99999999", "05-31", ["policy_not_found"]),
    ],
)
def test_policy_is_checked_after_the_letter_is_read(
    client: TestClient, number: str, day: str, codes: list[str]
) -> None:
    letter = LETTER.format(number=number, day=day).encode()
    uploaded = client.post("/api/v1/claims/upload", files={"file": ("a.txt", letter)}).json()
    assert uploaded["warnings"] == []

    read = client.post(f"/api/v1/claims/{uploaded['id']}/extraction").json()

    assert read["status"] == "EXTRACTED"
    assert [warning["code"] for warning in read["warnings"]] == codes
    assert client.get(f"/api/v1/claims/{uploaded['id']}").json() == read
