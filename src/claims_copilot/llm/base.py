"""What the app needs from any AI provider, so Claude, Bedrock or a fake can be swapped."""

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Tool:
    """A form the AI is asked to fill in. The schema lists its fields."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class Reply:
    """The filled-in form, or None if the AI gave no usable one, and the tokens it cost."""

    tool_input: dict[str, Any] | None
    input_tokens: int = 0
    output_tokens: int = 0
    model: str | None = None


class LLMError(Exception):
    """The AI could not be used, for example because of a timeout or a missing sign-in."""


class LLMProvider(Protocol):
    def ask(self, system: str, prompt: str, tool: Tool) -> Reply: ...
