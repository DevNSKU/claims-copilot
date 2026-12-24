import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from anthropic import Anthropic, AnthropicBedrock, DefaultHttpxClient

from claims_copilot.ingest.extract import RECORD_CLAIM
from claims_copilot.llm.base import LLMError
from claims_copilot.llm.claude import BedrockProvider, ClaudeProvider
from claims_copilot.llm.record import cost_usd

ANSWER = {"policy_number": {"value": "POL-12345678", "evidence": "POL-12345678"}}


def tool_use(name: str = "record_claim") -> dict[str, Any]:
    return {"type": "tool_use", "id": "toolu_1", "name": name, "input": ANSWER}


def message(stop_reason: str, *content: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-test",
        "content": list(content),
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 300},
    }


def provider(handler: Callable[[httpx2.Request], httpx2.Response]) -> ClaudeProvider:
    http_client = DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    client = Anthropic(api_key="not-a-real-key", http_client=http_client, max_retries=0)
    return ClaudeProvider("claude-test", client)


def test_request_asks_for_the_form_and_the_reply_is_read() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=message("tool_use", tool_use()))

    reply = provider(handler).ask("the rules", "the email", RECORD_CLAIM)

    assert reply.tool_input == ANSWER
    assert (reply.input_tokens, reply.output_tokens) == (1200, 300)
    assert reply.model == "claude-test"
    body = sent[0]
    assert body["model"] == "claude-test"
    assert body["system"] == "the rules"
    assert body["messages"] == [{"role": "user", "content": "the email"}]
    assert body["tool_choice"]["type"] == "auto"
    tool = body["tools"][0]
    assert tool["name"] == "record_claim"
    assert tool["strict"] is True


def test_every_object_in_the_form_is_closed_and_requires_all_its_fields() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=message("tool_use", tool_use()))

    provider(handler).ask("", "the email", RECORD_CLAIM)

    schema = sent[0]["tools"][0]["input_schema"]
    for part in [schema, *schema["$defs"].values()]:
        assert part["additionalProperties"] is False
        assert part["required"] == list(part["properties"])


@pytest.mark.parametrize(
    "response",
    [
        message("end_turn", {"type": "text", "text": "I cannot find a claim."}),
        message("max_tokens", tool_use()),
        message("refusal"),
        message("schema_enforcement_failed", tool_use()),
        message("tool_use", tool_use("another_tool")),
    ],
    ids=["no form", "cut off", "refusal", "form does not fit", "another tool"],
)
def test_unusable_reply_has_no_answer_but_counts_its_tokens(response: dict[str, Any]) -> None:
    reply = provider(lambda _: httpx2.Response(200, json=response)).ask("", "email", RECORD_CLAIM)

    assert reply.tool_input is None
    assert reply.output_tokens == 300


def test_api_error_is_reported() -> None:
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}

    with pytest.raises(LLMError, match="busy"):
        provider(lambda _: httpx2.Response(529, json=error)).ask("", "email", RECORD_CLAIM)


def test_bedrock_sends_the_same_form_to_aws() -> None:
    sent: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(200, json=message("tool_use", tool_use()))

    client = AnthropicBedrock(
        aws_access_key="not-real",
        aws_secret_key="not-real",
        aws_region="us-east-1",
        http_client=DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )
    reply = BedrockProvider("global.anthropic.claude-test", client).ask(
        "the rules", "the email", RECORD_CLAIM
    )

    assert reply.tool_input == ANSWER
    assert reply.model == "global.anthropic.claude-test"
    assert cost_usd(reply.model, 10, 10) is None
    assert sent[0].url.host == "bedrock-runtime.us-east-1.amazonaws.com"
    assert json.loads(sent[0].content)["tools"][0]["strict"] is True
