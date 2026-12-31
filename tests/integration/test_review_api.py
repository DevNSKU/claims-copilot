"""The whole way through the API, from a letter to a payment, with a real database."""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from claims_copilot.api.claims import get_llm_provider
from claims_copilot.db.session import make_session_factory
from claims_copilot.llm.base import LLMError, LLMSetupError, Reply, Tool
from claims_copilot.main import create_app
from claims_copilot.seed import add_policies, add_users

LETTERS = Path(__file__).parents[2] / "data" / "claims"
CLAIMS = "/api/v1/claims"
ADJUSTER = {"Authorization": "Bearer demo-adjuster-key"}
VIEWER = {"Authorization": "Bearer demo-viewer-key"}


@pytest.fixture
def client(
    engine: Engine, test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    sessions = make_session_factory(engine)
    add_policies(sessions)
    add_users(sessions)
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    monkeypatch.setenv("LLM_PROVIDER", "demo")
    with TestClient(create_app(), headers=ADJUSTER) as client:
        yield client


def upload(client: TestClient, name: str = "claim-003.pdf") -> str:
    file = {"file": (name, (LETTERS / name).read_bytes())}
    created = client.post(f"{CLAIMS}/upload", files=file)
    assert created.status_code == 201, created.text
    return f"{CLAIMS}/{created.json()['id']}"


def assess(client: TestClient, claim: str) -> dict[str, Any]:
    started = client.post(f"{claim}/assessments")
    assert started.status_code == 202, started.text
    assessment: dict[str, Any] = client.get(started.headers["Location"]).json()
    return assessment


def full_split(client: TestClient, claim: str) -> list[dict[str, Any]]:
    """Every payee gets a role, and the first one gets the whole amount."""
    payees = client.get(f"{claim}/proposal").json()["split"]
    return [
        {"name": payees[0]["name"], "role": payees[0]["role"] or "insured", "share_percent": "100"}
    ]


def decide(client: TestClient, claim: str, key: str | None = None, **body: Any) -> Any:
    values = {"action": "approve", "proposal_version": 1, **body}
    headers = {"Idempotency-Key": key or str(uuid4())}
    return client.post(f"{claim}/decision", json=values, headers=headers)


def test_letter_becomes_a_payment_only_after_approval(client: TestClient) -> None:
    claim = upload(client)

    assert assess(client, claim)["status"] == "succeeded"
    assert client.get(claim).json()["status"] == "PROPOSED"
    proposal = client.get(f"{claim}/proposal").json()
    assert proposal["outcome"] == "APPROVE"
    assert proposal["label"] == "proposal"
    assert proposal["citations"][0]["section_id"].startswith("III.")
    assert client.get(f"{claim}/payments").json() == {"items": []}

    decided = decide(client, claim, split=full_split(client, claim), reason="Checked")

    assert decided.status_code == 201, decided.text
    paid = client.get(f"{claim}/payments").json()["items"]
    assert sum(Decimal(item["amount"]) for item in paid) == Decimal(proposal["amounts"]["payable"])
    assert client.get(claim).json()["status"] == "PAID"
    history = client.get(f"{claim}/audit").json()
    assert [(event["action"], event["actor_name"]) for event in history["items"]] == [
        ("claim_created", "alex.demo"),
        ("document_read", None),
        ("proposal_made", None),
        ("decision_approved", "alex.demo"),
    ]


def test_same_decision_sent_twice_pays_once(client: TestClient) -> None:
    claim = upload(client)
    assess(client, claim)
    body = {"split": full_split(client, claim), "reason": "Checked"}

    first = decide(client, claim, "one-key", **body)
    again = decide(client, claim, "one-key", **body)
    other_key = decide(client, claim, "other-key", **body)

    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()
    assert other_key.status_code == 409
    assert len(client.get(f"{claim}/payments").json()["items"]) == 1


EVE = {"name": "Eve", "role": "other", "share_percent": "100"}


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"proposal_version": 2}, "stale_proposal"),
        ({"split": [EVE]}, "decision_refused"),
        ({"split": None, "action": "reject", "reason": None}, "validation_error"),
        ({"payable": "1000000"}, "validation_error"),
    ],
)
def test_wrong_decision_pays_nothing(client: TestClient, change: dict[str, Any], code: str) -> None:
    claim = upload(client)
    assess(client, claim)
    body: dict[str, Any] = {"split": full_split(client, claim), "reason": "x"}

    answer = decide(client, claim, None, **(body | change))

    assert answer.json()["code"] == code
    assert client.get(f"{claim}/payments").json() == {"items": []}


@pytest.mark.parametrize("name", ["claim-005.pdf", "claim-009.pdf"])
def test_claim_without_active_policy_gets_no_proposal(client: TestClient, name: str) -> None:
    claim = upload(client, name)

    assert assess(client, claim)["status"] == "succeeded"

    assert client.get(claim).json()["status"] == "NEEDS_INFO"
    assert client.get(f"{claim}/proposal").status_code == 404


def test_corrected_claim_needs_a_new_proposal(client: TestClient) -> None:
    claim = upload(client)
    assess(client, claim)
    before = client.get(claim)
    change = {"description": "Water came from a slow leak for weeks.", "reason": "Phone call"}

    fixed = client.patch(
        f"{claim}/fields", json=change, headers={"If-Match": before.headers["ETag"]}
    )
    stale = client.patch(
        f"{claim}/fields", json=change, headers={"If-Match": before.headers["ETag"]}
    )

    assert fixed.json()["status"] == "EXTRACTED"
    assert stale.status_code == 412
    assert decide(client, claim, split=full_split(client, claim)).status_code == 409
    assess(client, claim)
    proposal = client.get(f"{claim}/proposal").json()
    assert (proposal["version"], proposal["outcome"]) == (2, "REJECT")
    assert proposal["citations"][0]["section_id"] == "V.B"


def test_going_against_the_proposal_needs_a_reason(client: TestClient) -> None:
    claim = upload(client)
    assess(client, claim)
    version = client.get(claim).headers["ETag"]
    change = {"description": "A river flooded the kitchen.", "reason": "Phone call"}
    client.patch(f"{claim}/fields", json=change, headers={"If-Match": version})
    assess(client, claim)
    split = full_split(client, claim)

    refused = decide(client, claim, proposal_version=2, split=split)
    approved = decide(client, claim, proposal_version=2, split=split, reason="Pipe, not river")

    assert refused.json()["code"] == "decision_refused"
    assert "REJECT" in refused.json()["detail"]
    assert approved.status_code == 201


class BrokenAI:
    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        raise LLMError("credit balance is too low for key abc")


def test_broken_ai_leaves_the_claim_as_it_was(client: TestClient, engine: Engine) -> None:
    claim = upload(client)
    app: Any = client.app
    app.dependency_overrides[get_llm_provider] = BrokenAI

    failed = assess(client, claim)

    assert failed["status"] == "failed"
    assert "credit" not in failed["error"]
    assert client.get(claim).json()["status"] == "RECEIVED"
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT status FROM llm_calls")) == "error"
    app.dependency_overrides.clear()
    assert assess(client, claim)["status"] == "succeeded"


class StoppedOllama:
    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        raise LLMSetupError("Start Ollama, then try again.")


def test_adjuster_sees_what_the_ai_needs(client: TestClient) -> None:
    claim = upload(client)
    app: Any = client.app
    app.dependency_overrides[get_llm_provider] = StoppedOllama

    failed = assess(client, claim)
    refused = client.post(f"{claim}/extraction").json()

    assert failed["error"] == "Start Ollama, then try again."
    assert refused["code"] == "ai_unavailable"
    assert "Start Ollama" in refused["detail"]
    app.dependency_overrides.clear()


def test_only_one_assessment_at_a_time(client: TestClient, engine: Engine) -> None:
    claim = upload(client)
    insert = text(
        "INSERT INTO assessments (id, claim_id, status, created_at)"
        " VALUES (gen_random_uuid(), :claim, 'running', now() - make_interval(mins => :age))"
    )
    with engine.begin() as connection:
        connection.execute(insert, {"claim": claim.rpartition("/")[2], "age": 1})
    assert client.post(f"{claim}/assessments").json()["code"] == "already_running"

    with engine.begin() as connection:
        connection.execute(text("UPDATE assessments SET created_at = now() - interval '1 hour'"))
    assert client.post(f"{claim}/assessments").status_code == 202


def test_keys_and_roles(client: TestClient, engine: Engine) -> None:
    claim = upload(client)
    no_key = TestClient(client.app)

    for path in (CLAIMS, claim, f"{claim}/audit", f"{claim}/payments", f"{CLAIMS}/summary"):
        refused = no_key.get(path)
        assert refused.status_code == 401
        assert refused.headers["WWW-Authenticate"] == "Bearer"
    assert no_key.get(CLAIMS, headers={"Authorization": "Bearer wrong"}).status_code == 401

    assert client.get(claim, headers=VIEWER).status_code == 200
    for method, path in (("POST", "assessments"), ("POST", "extraction")):
        assert client.request(method, f"{claim}/{path}", headers=VIEWER).status_code == 403
    with engine.begin() as connection:
        connection.execute(text("UPDATE api_keys SET revoked_at = now()"))
    assert client.get(claim).status_code == 401


def test_list_filters_and_summary(client: TestClient) -> None:
    claim = upload(client)
    upload(client, "claim-005.pdf")
    assess(client, claim)
    number = client.get(claim).json()["claim_number"]

    def listed(**params: str) -> list[str]:
        items = client.get(CLAIMS, params=params).json()["items"]
        return [item["claim_number"] for item in items]

    assert listed(status="PROPOSED") == [number]
    assert listed(q=number.lower()) == [number]
    assert listed(q="%") == []
    assert client.get(CLAIMS, params={"status": "LOST"}).status_code == 422
    summary = client.get(f"{CLAIMS}/summary").json()
    assert summary["by_status"]["PROPOSED"] == summary["by_status"]["RECEIVED"] == 1
    assert summary["approved_today"] == 0


def test_history_cannot_be_changed(client: TestClient, engine: Engine) -> None:
    upload(client)

    for change in ("DELETE FROM audit_events", "UPDATE audit_events SET action = 'x'"):
        with pytest.raises(Exception, match="can only be added to"), engine.begin() as connection:
            connection.execute(text(change))
