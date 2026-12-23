"""An AI stand-in for tests: it gives prepared replies in order and remembers the prompts."""

from collections.abc import Iterable

from claims_copilot.llm.base import Reply, Tool


class FakeProvider:
    def __init__(self, replies: Iterable[Reply]) -> None:
        self._replies = iter(replies)
        self.prompts: list[str] = []

    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        self.prompts.append(prompt)
        reply = next(self._replies, None)
        if reply is None:
            raise AssertionError(f"FakeProvider has no reply for request {len(self.prompts)}")
        return reply
