from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from claims_copilot.api.claims import get_claim_repository, get_llm_provider
from claims_copilot.db.repositories import InMemoryClaimRepository
from claims_copilot.llm.base import Reply
from claims_copilot.llm.demo import DemoProvider
from claims_copilot.llm.fake import FakeProvider
from claims_copilot.main import create_app

CLAIMS_URL = "/api/v1/claims"
PDF = (Path(__file__).parents[2] / "data/claims/claim-002.pdf").read_bytes()
QUOTES = {
    "policy_number": ("POL-78142594", "POL-78142594"),
    "claimant_name": ("Carla Eriksen", "Carla Eriksen"),
    "loss_date": ("2026-08-05", "eight days ago"),
    "reported_amount": ("42100.00", "The total cost of the damage is $42,100.00"),
    "description": ("Hail broke roof tiles.", "Hail broke several roof tiles"),
}


def test_uploaded_pdf_is_read_and_the_claim_is_filled_in() -> None:
    answer = {name: {"value": value, "evidence": quote} for name, (value, quote) in QUOTES.items()}
    payees = [{"value": "Carla Eriksen", "evidence": "make the payment to me"}]
    repository = InMemoryClaimRepository()
    provider = FakeProvider([Reply({**answer, "payee_names": payees})])
    app = create_app()
    app.dependency_overrides[get_claim_repository] = lambda: repository
    app.dependency_overrides[get_llm_provider] = lambda: provider
    client = TestClient(app)
    claim_url = client.post(f"{CLAIMS_URL}/upload", files={"file": ("a.pdf", PDF)}).headers[
        "location"
    ]

    response = client.post(f"{claim_url}/extraction")

    assert response.status_code == 200
    claim = response.json()
    assert claim["status"] == "EXTRACTED"
    assert claim["reported_amount"] == "42100.00"
    assert claim["loss_date"] == "2026-08-05"
    assert claim["payees"] == [
        {"name": "Carla Eriksen", "role": "insured", "share_percent": "100.00"}
    ]
    assert claim["extraction"]["fields"]["loss_date"]["evidence"] == "eight days ago"
    assert client.get(claim_url).json() == claim
    assert client.post(f"{claim_url}/extraction").status_code == 409
    assert client.post(f"{CLAIMS_URL}/{uuid4()}/extraction").status_code == 404


def test_claim_shows_that_the_demo_reader_read_it() -> None:
    repository = InMemoryClaimRepository()
    app = create_app()
    app.dependency_overrides[get_claim_repository] = lambda: repository
    app.dependency_overrides[get_llm_provider] = DemoProvider
    client = TestClient(app)
    created = client.post(f"{CLAIMS_URL}/upload", files={"file": ("a.pdf", PDF)})

    claim = client.post(f"{created.headers['location']}/extraction").json()

    assert claim["extraction"]["model"] == "demo-reader"
    assert claim["status"] == "NEEDS_INFO"
    assert claim["reported_amount"] == "42100.00"
    assert claim["loss_date"] is None
    assert claim["extraction"]["missing"] == ["loss_date"]
