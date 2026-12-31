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


class LLMSetupError(LLMError):
    """The AI needs something from the user. The message says what, and is safe to show."""


class LLMProvider(Protocol):
    def ask(self, system: str, prompt: str, tool: Tool) -> Reply: ...


def require_every_field(schema: dict[str, Any]) -> dict[str, Any]:
    """Make the AI write every field, using null for "not in the document"."""
    definitions = {
        name: (
            {**definition, "required": list(definition["properties"])}
            if "properties" in definition
            else definition
        )
        for name, definition in schema.get("$defs", {}).items()
    }
    return {**schema, "$defs": definitions, "required": list(schema["properties"])}
