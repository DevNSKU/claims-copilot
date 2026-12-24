import asyncio
from typing import Any

import httpx2
from fastapi.testclient import TestClient
from mcp import Client

from claims_copilot.mcp_server import make_server

from .test_review_api import client, upload

__all__ = ["client"]


def through(client: TestClient, key: str = "demo-viewer-key") -> httpx2.Client:
    """An HTTP client that reaches the app in this test, without a port."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        answer = client.request(
            request.method, str(request.url), headers={"Authorization": f"Bearer {key}"}
        )
        return httpx2.Response(answer.status_code, content=answer.content)

    return httpx2.Client(base_url="http://testserver", transport=httpx2.MockTransport(handler))


def call(http: httpx2.Client, name: str, arguments: dict[str, Any]) -> Any:
    async def run() -> Any:
        async with Client(make_server(http)) as session:
            return await session.call_tool(name, arguments)

    return asyncio.run(run())


def test_there_are_only_read_only_tools(client: TestClient) -> None:
    async def run() -> Any:
        async with Client(make_server(through(client))) as session:
            return await session.list_tools()

    tools = asyncio.run(run()).tools

    assert {tool.name for tool in tools} == {"search_policy", "get_claim_status"}
    assert all(tool.annotations.read_only_hint for tool in tools)


def test_search_and_status(client: TestClient) -> None:
    claim = upload(client)
    number = client.get(claim).json()["claim_number"]

    clauses = call(through(client), "search_policy", {"question": "a pipe burst"})
    status = call(through(client), "get_claim_status", {"claim_number": number.lower()})

    assert clauses.structured_content["items"][0]["section_id"] == "III.A"
    assert status.structured_content["status"] == "RECEIVED"
    assert "claimant_name" not in status.structured_content


def test_problems_are_told_plainly(client: TestClient) -> None:
    wrong_key = call(through(client, "wrong"), "search_policy", {"question": "pipe"})
    missing = call(through(client), "get_claim_status", {"claim_number": "CLM-1"})
    odd_form = call(
        through(client), "search_policy", {"question": "x", "form_code": "../../claims"}
    )

    assert wrong_key.is_error and "CLAIMS_API_KEY" in wrong_key.content[0].text
    assert missing.is_error and "no claim" in missing.content[0].text
    assert odd_form.is_error
