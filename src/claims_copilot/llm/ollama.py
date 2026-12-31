"""Ask a model on this computer to fill in a form, through Ollama. No letter leaves the computer."""

import json
from http import HTTPStatus
from threading import Lock
from typing import Any

import httpx2

from claims_copilot.llm.base import LLMError, LLMSetupError, Reply, Tool, require_every_field

# A small computer can need minutes for one answer.
TIMEOUT = httpx2.Timeout(240.0, connect=5.0)
MAX_ANSWER_TOKENS = 1500
NAME_PREFIX = "ollama/"


class OllamaProvider:
    def __init__(
        self, model: str, url: str, context: int, client: httpx2.Client | None = None
    ) -> None:
        self._model = model
        self._url = url
        self._context = context
        self._client = client or httpx2.Client(base_url=url, timeout=TIMEOUT)
        # Two answers at once would make both slower, so the second one waits.
        self._one_at_a_time = Lock()

    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        with self._one_at_a_time:
            thinks = self._check_model()
            body = {
                "model": self._model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "format": require_every_field(tool.input_schema),
                "stream": False,
                # Without these two, Ollama drops a part of a long letter and says nothing.
                "truncate": False,
                "shift": False,
                "options": {
                    "temperature": 0,
                    "num_ctx": self._context,
                    "num_predict": MAX_ANSWER_TOKENS,
                },
                **({"think": False} if thinks else {}),
            }
            answer = self._post("/api/chat", body)
        return read_answer(answer, NAME_PREFIX + self._model)

    def _check_model(self) -> bool:
        """Refuse a model that runs on someone else's computer. Return whether it can think."""
        about = self._post("/api/show", {"model": self._model})
        if about.get("remote_host") or self._model.endswith(("-cloud", ":cloud")):
            raise LLMSetupError(
                f"The model {self._model} runs in the cloud, so letters would leave this "
                "computer. Choose a local model."
            )
        return "thinking" in about.get("capabilities", [])

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.post(path, json=body)
        except httpx2.ConnectError as error:
            raise LLMSetupError(
                f"Ollama cannot be reached at {self._url}. Start Ollama, then try again."
            ) from error
        except httpx2.TimeoutException as error:
            raise LLMSetupError(
                "The local model took too long to answer. Try again, or use a smaller model."
            ) from error
        except httpx2.HTTPError as error:
            raise LLMError(str(error)) from error
        if response.status_code == HTTPStatus.NOT_FOUND:
            raise LLMSetupError(
                f"The model {self._model} is not on this computer. "
                f"Download it with: ollama pull {self._model}"
            )
        if response.status_code == HTTPStatus.BAD_REQUEST and "context" in response.text:
            raise LLMSetupError(
                "The letter is too long for the local model. Set OLLAMA_CONTEXT higher, "
                "or use another AI."
            )
        if response.is_error:
            raise LLMError(f"Ollama answered {response.status_code}: {response.text[:500]}")
        try:
            answer = response.json()
        except ValueError as error:
            raise LLMError("Ollama sent an answer that is not JSON") from error
        if not isinstance(answer, dict):
            raise LLMError("Ollama sent an unexpected answer")
        return answer


def read_answer(answer: dict[str, Any], model: str) -> Reply:
    form = None
    if answer.get("done_reason") == "stop":
        try:
            form = json.loads(answer["message"]["content"])
        except (KeyError, TypeError, ValueError):
            form = None
    return Reply(
        tool_input=form if isinstance(form, dict) else None,
        input_tokens=answer.get("prompt_eval_count", 0),
        output_tokens=answer.get("eval_count", 0),
        model=model,
    )
