"""Remember every AI call: what was asked, what came back, how long it took and its cost."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from time import perf_counter
from typing import Any

from claims_copilot.llm.base import LLMError, LLMProvider, Reply, Tool
from claims_copilot.llm.ollama import NAME_PREFIX

# US dollars per million tokens (input, output), checked 2026-12-23.
PRICES = {
    "claude-opus-5-6": (Decimal("4"), Decimal("20")),
    "claude-sonnet-5-6": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "demo-reader": (Decimal("0"), Decimal("0")),
}


def cost_usd(model: str | None, input_tokens: int, output_tokens: int) -> Decimal | None:
    """The price of a call, or None if the price of this model is not known."""
    if model is not None and model.startswith(NAME_PREFIX):
        return Decimal("0")
    if model not in PRICES:
        return None
    input_price, output_price = PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


@dataclass(frozen=True)
class LLMCall:
    purpose: str
    prompt: str
    latency_ms: int
    reply: Reply | None

    @property
    def answer(self) -> dict[str, Any] | None:
        """The answer in a form PostgreSQL can store: it refuses the zero character."""
        if self.reply is None or self.reply.tool_input is None:
            return None
        safe = json.dumps(self.reply.tool_input).replace("\\u0000", "")
        answer: dict[str, Any] = json.loads(safe)
        return answer


class RecordingProvider:
    def __init__(self, provider: LLMProvider, save: Callable[[LLMCall], None]) -> None:
        self._provider = provider
        self._save = save

    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        started = perf_counter()

        def record(reply: Reply | None) -> None:
            latency = round((perf_counter() - started) * 1000)
            self._save(LLMCall(tool.name, prompt, latency, reply))

        try:
            reply = self._provider.ask(system, prompt, tool)
        except LLMError:
            record(None)
            raise
        record(reply)
        return reply
