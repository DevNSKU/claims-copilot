"""The admin pages, and the rules for changing who can use the app."""

import re
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from claims_copilot.config import Settings
from claims_copilot.db.session import make_session_factory
from claims_copilot.db.users import PostgresUserStore, UserChangeError
from claims_copilot.domain.models import UserCreate, UserRole
from claims_copilot.web.admin import reader_name

from .conftest import alembic_config
from .test_review_api import client, upload

__all__ = ["client"]

MIN = {"username": "m.lee", "display_name": "Min Lee", "role": "adjuster"}


def sign_in(client: TestClient, key: str) -> TestClient:
    browser = TestClient(client.app)
    browser.post("/login", data={"key": key})
    return browser


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    return sign_in(client, "demo-admin-key")


@pytest.fixture
def store(engine: Engine) -> PostgresUserStore:
    return PostgresUserStore(make_session_factory(engine))


def user_id(engine: Engine, username: str) -> UUID:
    with engine.connect() as connection:
        found = connection.scalar(
            text("SELECT id FROM users WHERE username = :name"), {"name": username}
        )
    assert isinstance(found, UUID)
    return found


def shown_key(page: str) -> str:
    found = re.search(r'value="(ck_[^"]+)"', page)
    assert found is not None
    return found[1]


def works(client: TestClient, key: str) -> bool:
    headers = {"Authorization": f"Bearer {key}"}
    return client.get("/api/v1/claims", headers=headers).status_code == 200


def test_added_user_can_sign_in_and_the_key_is_shown_once(
    admin: TestClient, engine: Engine
) -> None:
    answer = admin.post("/users", data=MIN)
    key = shown_key(answer.text)

    assert answer.headers["Cache-Control"] == "no-store"
    assert "Min Lee · adjuster" in sign_in(admin, key).get("/claims").text
    page = admin.get("/users").text
    assert "User added</strong>: m.lee as adjuster, by sara.demo" in page
    assert key not in page
    with engine.connect() as connection:
        saved = connection.scalars(text("SELECT audit_events::text FROM audit_events")).all()
    assert saved and not any(key in event for event in saved)


def test_new_key_replaces_the_old_one(admin: TestClient, engine: Engine) -> None:
    alex = user_id(engine, "alex.demo")

    page = admin.post(f"/users/{alex}/key").text

    assert "The old key has stopped working" in page
    assert works(admin, shown_key(page))
    assert not works(admin, "demo-adjuster-key")


def test_role_change_counts_at_once(admin: TestClient, engine: Engine) -> None:
    alex = sign_in(admin, "demo-adjuster-key")
    page = admin.post(f"/users/{user_id(engine, 'alex.demo')}/role", data={"role": "viewer"}).text

    assert "alex.demo, from adjuster to viewer, by sara.demo" in page
    assert alex.post("/claims", files={"file": ("a.txt", b"hello")}).status_code == 403


def test_turned_off_user_is_signed_out_until_turned_on(admin: TestClient, engine: Engine) -> None:
    alex = sign_in(admin, "demo-adjuster-key")
    url = f"/users/{user_id(engine, 'alex.demo')}"

    assert "Turned off" in admin.post(f"{url}/active", data={"active": "false"}).text
    assert alex.get("/claims").url.path == "/login"
    assert not works(admin, "demo-adjuster-key")
    assert "Turn them on first" in admin.post(f"{url}/key").text

    admin.post(f"{url}/active", data={"active": "true"})
    assert works(admin, "demo-adjuster-key")


def test_same_change_twice_is_saved_once(admin: TestClient, engine: Engine) -> None:
    url = f"/users/{user_id(engine, 'vic.demo')}"
    for _ in range(2):
        admin.post(f"{url}/active", data={"active": "false"})
        page = admin.post(f"{url}/role", data={"role": "adjuster"}).text

    assert page.count("User turned off</strong>") == 1
    assert page.count("Role changed</strong>") == 1


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"username": "alex.demo"}, "already taken"),
        ({"username": "Min Lee"}, "small letters"),
        ({"username": ""}, "small letters"),
        ({"display_name": " "}, "1 to 100"),
        ({"display_name": "Min\x00Lee"}, "1 to 100"),
        ({"role": "boss"}, "Role"),
    ],
)
def test_wrong_new_user_shows_the_problem(
    admin: TestClient, changes: dict[str, str], message: str
) -> None:
    answer = admin.post("/users", data=MIN | changes)

    assert answer.status_code == 422
    alert = re.search(r'role="alert">([^<]+)<', answer.text)
    assert alert is not None and message in alert[1]


def test_name_is_shown_as_text(admin: TestClient) -> None:
    admin.post("/users", data=MIN | {"display_name": "<b>Min</b>"})

    assert "&lt;b&gt;Min&lt;/b&gt;" in admin.get("/users").text


def test_admin_cannot_change_their_own_account(admin: TestClient, engine: Engine) -> None:
    url = f"/users/{user_id(engine, 'sara.demo')}"

    for path, data in (
        ("role", {"role": "adjuster"}),
        ("active", {"active": "false"}),
        ("key", {}),
    ):
        answer = admin.post(f"{url}/{path}", data=data)
        assert answer.status_code == 422
        assert "cannot change your own account" in answer.text
    assert works(admin, "demo-admin-key")


def test_unknown_user_is_explained(admin: TestClient) -> None:
    answer = admin.post(f"/users/{uuid4()}/key")

    assert answer.status_code == 422
    assert "This user was not found" in answer.text


def test_two_admins_cannot_turn_each_other_off(client: TestClient, engine: Engine) -> None:
    store = PostgresUserStore(make_session_factory(engine))
    sara = user_id(engine, "sara.demo")
    store.add(UserCreate(username="o.kim", display_name="Oh Kim", role=UserRole.ADMIN), sara)
    kim = user_id(engine, "o.kim")

    def turn_off(pair: tuple[UUID, UUID]) -> bool:
        try:
            store.set_active(pair[0], False, pair[1])
        except UserChangeError:
            return False
        return True

    for _ in range(10):
        with ThreadPoolExecutor(max_workers=2) as pool:
            done = list(pool.map(turn_off, [(sara, kim), (kim, sara)]))
        assert sorted(done) == [False, True]
        with engine.begin() as connection:
            connection.execute(text("UPDATE users SET disabled_at = NULL"))


@pytest.mark.parametrize("key", ["demo-adjuster-key", "demo-viewer-key"])
def test_only_an_admin_can_open_or_use_the_admin_pages(
    client: TestClient, engine: Engine, key: str
) -> None:
    browser = sign_in(client, key)
    vic = user_id(engine, "vic.demo")

    assert 'href="/users"' not in browser.get("/claims").text
    for path in ("/users", "/settings"):
        assert browser.get(path).status_code == 403
    assert browser.post("/users", data=MIN).status_code == 403
    for path, data in (("role", {"role": "admin"}), ("active", {"active": "false"}), ("key", {})):
        assert browser.post(f"/users/{vic}/{path}", data=data).status_code == 403


def test_admin_can_see_claims_but_not_work_on_them(client: TestClient, admin: TestClient) -> None:
    claim = upload(client)
    page = f"/claims/{claim.rsplit('/', 1)[1]}"
    headers = {"Authorization": "Bearer demo-admin-key"}

    text = admin.get(page).text
    assert "CLM-" in text and "Assess this claim" not in text and "Correct the details" not in text
    assert "New claim from" not in admin.get("/claims").text
    assert admin.post("/claims", files={"file": ("a.txt", b"hello")}).status_code == 403
    for action in ("assess", "correct", "decide"):
        assert admin.post(f"{page}/{action}").status_code == 403
    assert client.post(f"{claim}/assessments", headers=headers).status_code == 403


def test_form_from_another_site_is_refused(admin: TestClient) -> None:
    answer = admin.post("/users", data=MIN, headers={"Origin": "https://evil.example"})

    assert answer.status_code == 403


def test_settings_show_the_cost_of_this_month_and_no_secrets(
    client: TestClient, admin: TestClient, engine: Engine
) -> None:
    claim = upload(client).rsplit("/", 1)[1]
    add_call = text(
        "INSERT INTO llm_calls (id, claim_id, purpose, input_tokens, output_tokens, cost_usd,"
        " latency_ms, status, prompt, created_at) VALUES (gen_random_uuid(), :claim, 'extract', 1,"
        " 1, :cost, 1, 'ok', '', date_trunc('month', now()) + CAST(:after AS interval))"
    )
    with engine.begin() as connection:
        for cost, after in ((Decimal("1.25"), "0"), (Decimal("7"), "-1 second")):
            connection.execute(add_call, {"claim": claim, "cost": cost, "after": after})

    page = admin.get("/settings").text

    assert "Demo reader (free)" in page
    assert "$1.25" in page
    assert "postgresql" not in page


def test_reader_name_says_when_it_is_paid() -> None:
    names = {name: reader_name(Settings(llm_provider=name)) for name in ("claude", "bedrock")}

    assert all("(paid)" in name for name in names.values())
    assert reader_name(Settings(llm_provider="ollama", ollama_model="small")) == (
        "Local model with Ollama, small (free)"
    )


def test_going_back_makes_admins_viewers(
    store: PostgresUserStore, engine: Engine, test_database_url: str
) -> None:
    store.add_missing("sara.demo", "Sara Demo", UserRole.ADMIN)
    config = alembic_config(test_database_url)
    try:
        command.downgrade(config, "0013")
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT role FROM users")) == "viewer"
    finally:
        command.upgrade(config, "head")
