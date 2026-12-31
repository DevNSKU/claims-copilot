import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx2
import pytest

from claims_copilot.config import Settings
from claims_copilot.ingest.extract import RECORD_CLAIM
from claims_copilot.llm.base import LLMError, LLMSetupError, Reply
from claims_copilot.llm.choose import choose_provider
from claims_copilot.llm.ollama import OllamaProvider
from claims_copilot.llm.record import cost_usd

ANSWER = {"policy_number": {"value": "POL-12345678", "evidence": "POL-12345678"}}
LOCAL = {"capabilities": ["completion"]}
TOO_LONG = "the prompt is longer than the context length currently available to the model"

Handler = Callable[[httpx2.Request], httpx2.Response]


def chat_answer(content: str = json.dumps(ANSWER), done_reason: str = "stop") -> dict[str, Any]:
    return {
        "message": {"role": "assistant", "content": content},
        "done_reason": done_reason,
        "prompt_eval_count": 1200,
        "eval_count": 300,
    }


def ask(chat: Handler, model: str = "small", about: dict[str, Any] = LOCAL) -> Reply:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return (
            httpx2.Response(200, json=about) if request.url.path == "/api/show" else chat(request)
        )

    client = httpx2.Client(base_url="http://ollama", transport=httpx2.MockTransport(handler))
    provider = OllamaProvider(model, "http://ollama", 8192, client)
    return provider.ask("the rules", "the letter", RECORD_CLAIM)


def always(status: int, body: Any) -> Handler:
    return lambda _: httpx2.Response(status, json=body)


def test_request_asks_for_the_form_and_the_reply_is_read() -> None:
    sent: list[dict[str, Any]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=chat_answer())

    reply = ask(chat)

    assert reply == Reply(ANSWER, 1200, 300, "ollama/small")
    body = sent[0]
    assert [message["content"] for message in body["messages"]] == ["the rules", "the letter"]
    assert body["format"]["required"] == list(RECORD_CLAIM.input_schema["properties"])
    assert body["options"]["num_ctx"] == 8192
    assert "think" not in body


def test_a_long_letter_is_never_cut_silently() -> None:
    sent: list[dict[str, Any]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(400, json={"error": TOO_LONG})

    with pytest.raises(LLMSetupError, match="too long"):
        ask(chat)

    assert sent[0]["truncate"] is False
    assert sent[0]["shift"] is False


def test_thinking_is_turned_off_for_models_that_can_think() -> None:
    sent: list[dict[str, Any]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=chat_answer())

    ask(chat, about={"capabilities": ["completion", "thinking"]})

    assert sent[0]["think"] is False


@pytest.mark.parametrize(
    "answer",
    [chat_answer(done_reason="length"), chat_answer("not a form"), chat_answer("[]"), {}],
    ids=["cut off", "not JSON", "not a form", "empty"],
)
def test_unusable_answer_counts_as_no_answer(answer: dict[str, Any]) -> None:
    assert ask(always(200, answer)).tool_input is None


@pytest.mark.parametrize(
    ("model", "about"),
    [("big:120b-cloud", LOCAL), ("big:cloud", LOCAL), ("mine", {"remote_host": "ollama.com"})],
)
def test_cloud_model_never_gets_the_letter(model: str, about: dict[str, Any]) -> None:
    def chat(_: httpx2.Request) -> httpx2.Response:
        pytest.fail("the letter was sent")

    with pytest.raises(LLMSetupError, match="cloud"):
        ask(chat, model, about)


def test_missing_model_says_how_to_get_it() -> None:
    with pytest.raises(LLMSetupError, match="ollama pull small"):
        ask(always(404, {"error": "model 'small' not found"}))


@pytest.mark.parametrize(
    ("problem", "message"),
    [
        (httpx2.ConnectError("refused"), "Start Ollama"),
        (httpx2.ReadTimeout("slow"), "too long to answer"),
    ],
)
def test_unreachable_ollama_says_what_to_do(problem: Exception, message: str) -> None:
    def chat(_: httpx2.Request) -> httpx2.Response:
        raise problem

    with pytest.raises(LLMSetupError, match=message):
        ask(chat)


@pytest.mark.parametrize(
    "chat",
    [always(500, {"error": "out of memory"}), always(200, []), lambda _: httpx2.Response(200)],
    ids=["server error", "not an object", "not JSON"],
)
def test_other_problems_keep_their_details_private(chat: Handler) -> None:
    with pytest.raises(LLMError) as caught:
        ask(chat)

    assert not isinstance(caught.value, LLMSetupError)


def test_one_setting_chooses_ollama_and_it_costs_nothing() -> None:
    assert isinstance(choose_provider(Settings(llm_provider="ollama")), OllamaProvider)
    assert cost_usd("ollama/small", 5000, 300) == Decimal("0")
