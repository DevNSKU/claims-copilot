"""The web pages, used the way a browser uses them."""

import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from claims_copilot.web.pages import COOKIE

from .test_review_api import LETTERS, client

__all__ = ["client"]


@pytest.fixture
def browser(client: TestClient) -> Iterator[TestClient]:
    browser = TestClient(client.app)
    signed_in = browser.post("/login", data={"key": "demo-adjuster-key"})
    assert signed_in.url.path == "/claims"
    yield browser


def upload(browser: TestClient, content: bytes | None = None) -> str:
    content = content or (LETTERS / "claim-003.pdf").read_bytes()
    page = browser.post("/claims", files={"file": ("letter", content)})
    assert page.status_code == 200, page.text
    return page.url.path


def decision_form(page: str, **changes: Any) -> dict[str, Any]:
    names = re.findall(r'name="payee" value="([^"]+)"', page)
    key = re.search(r'name="key" value="([^"]+)"', page)
    assert key is not None
    return {
        "key": key[1],
        "proposal_version": "1",
        "action": "approve",
        "payee": names,
        "role": ["insured", *["other"] * (len(names) - 1)],
        "share": ["100", *[""] * (len(names) - 1)],
        "reason": "Checked",
        **changes,
    }


def test_upload_assess_and_approve(browser: TestClient) -> None:
    url = upload(browser)
    assert "Assess this claim" in browser.get(url).text

    page = browser.post(f"{url}/assess").text
    assert "Suggested: <strong>Approve</strong>" in page
    assert "Payments</h2>" not in page

    paid = browser.post(f"{url}/decide", data=decision_form(page)).text
    assert "Payments</h2>" in paid
    assert "Decision approved" in paid
    assert "Your decision" not in paid


def test_double_click_on_approve_pays_once(browser: TestClient) -> None:
    url = upload(browser)
    form = decision_form(browser.post(f"{url}/assess").text)

    pages = [browser.post(f"{url}/decide", data=form).text for _ in range(2)]

    assert pages[0].count("Decision approved") == pages[1].count("Decision approved") == 1


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"action": "reject", "reason": ""}, "reason"),
        ({"share": ["60"]}, "100"),
        ({"share": ["lots"]}, "decimal"),
        ({"proposal_version": "7"}, "latest proposal"),
    ],
)
def test_wrong_form_shows_the_problem(
    browser: TestClient, changes: dict[str, Any], message: str
) -> None:
    url = upload(browser)
    form = decision_form(browser.post(f"{url}/assess").text, **changes)

    answer = browser.post(f"{url}/decide", data=form)

    assert answer.status_code == 422
    alert = re.search(r'role="alert">([^<]+)<', answer.text)
    assert alert is not None
    assert message in alert[1]


def test_typed_values_stay_after_a_mistake(browser: TestClient) -> None:
    url = upload(browser)
    form = decision_form(browser.post(f"{url}/assess").text, share=["150"], reason="Agreed <today>")

    decision = browser.post(f"{url}/decide", data=form).text

    assert "Share percent must be less than or equal to 100" in decision
    assert 'value="150"' in decision
    assert "Agreed &lt;today&gt;</textarea>" in decision

    details = {"version": "1", "claimant_name": "Jo Rivera", "loss_date": "2999-01-01"}
    correction = browser.post(f"{url}/correct", data={**details, "reason": "Typo"}).text

    assert 'value="Jo Rivera"' in correction
    assert 'value="2999-01-01"' in correction
    assert 'value="Typo"' in correction


def test_details_are_not_called_missing_before_the_letter_is_read(browser: TestClient) -> None:
    page = browser.get(upload(browser)).text

    assert "Not read yet" in page
    assert "Missing" not in page


def test_browser_gets_a_page_for_an_error(browser: TestClient) -> None:
    html = {"Accept": "text/html"}

    lost = browser.get("/claims/00000000-0000-4000-8000-00000000dead", headers=html)
    api = browser.get("/api/v1/claims/nothing", headers=html)

    assert lost.status_code == 404
    assert "This claim was not found." in lost.text
    assert "All claims" in lost.text
    assert api.headers["content-type"] == "application/problem+json"


def test_correct_the_details(browser: TestClient) -> None:
    url = upload(browser)
    page = browser.get(url).text
    version = re.search(r'name="version" value="(\d+)"', page)
    assert version is not None
    form = {
        "version": version[1],
        "claimant_name": "Jordan <b>Rivera</b>",
        "reason": "Wrong name",
    }

    fixed = browser.post(f"{url}/correct", data=form).text
    stale = browser.post(f"{url}/correct", data=form)

    assert "Jordan &lt;b&gt;Rivera&lt;/b&gt;" in fixed
    assert stale.status_code == 422
    assert "Someone else changed this claim" in stale.text


def test_pages_need_a_key(client: TestClient) -> None:
    stranger = TestClient(client.app)

    assert stranger.get("/claims").url.path == "/login"
    assert stranger.post("/login", data={"key": "wrong"}).status_code == 401
    assert COOKIE not in stranger.cookies


def test_viewer_can_look_but_not_change(browser: TestClient) -> None:
    url = upload(browser)
    viewer = TestClient(browser.app)
    viewer.post("/login", data={"key": "demo-viewer-key"})

    page = viewer.get(url).text

    assert "Assess this claim" not in page
    assert "Correct the details" not in page
    for action in ("assess", "correct", "decide"):
        assert viewer.post(f"{url}/{action}").status_code == 403


def test_form_from_another_site_is_refused(browser: TestClient) -> None:
    url = upload(browser)

    answer = browser.post(f"{url}/assess", headers={"Origin": "https://evil.example"})

    assert answer.status_code == 403


def test_cookie_is_hidden_from_scripts(client: TestClient) -> None:
    stranger = TestClient(client.app, follow_redirects=False)
    cookie = stranger.post("/login", data={"key": "demo-adjuster-key"}).headers["set-cookie"]

    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie


def test_bad_file_is_explained(browser: TestClient) -> None:
    answer = browser.post("/claims", files={"file": ("empty.txt", b"")})

    assert answer.status_code == 422
    assert 'role="alert"' in answer.text
