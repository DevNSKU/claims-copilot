"""Ask Claude to fill in a form, directly or through AWS, with the official Anthropic library."""

from dataclasses import replace
from typing import Any

from anthropic import Anthropic, AnthropicBedrock, AnthropicError
from anthropic.types import Message

from claims_copilot.llm.base import LLMError, Reply, Tool

MAX_TOKENS = 16_000
TIMEOUT_SECONDS = 30.0


class ClaudeProvider:
    def __init__(self, model: str, client: Anthropic | AnthropicBedrock | None = None) -> None:
        self._model = model
        self._client = client or Anthropic(timeout=TIMEOUT_SECONDS)

    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        try:
            response = self._send(system, prompt, tool)
        except (AnthropicError, TypeError) as error:
            # The library raises TypeError when there is no sign-in.
            raise LLMError(str(error)) from error
        return read_response(response, tool)

    def _send(self, system: str, prompt: str, tool: Tool) -> Message:
        return self._client.messages.create(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            tools=[
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": require_every_field(tool.input_schema),
                    "strict": True,
                }
            ],
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            output_config={"effort": "low"},
        )


class BedrockProvider(ClaudeProvider):
    """Claude in your own AWS account. AWS sign-in and region come from the environment."""

    def __init__(self, model: str, client: AnthropicBedrock | None = None) -> None:
        super().__init__(model, client or AnthropicBedrock(timeout=TIMEOUT_SECONDS))

    def ask(self, system: str, prompt: str, tool: Tool) -> Reply:
        # AWS has its own prices, so the reply keeps the AWS name of the model.
        return replace(super().ask(system, prompt, tool), model=self._model)


def read_response(response: Message, tool: Tool) -> Reply:
    tool_input = None
    if response.stop_reason == "tool_use":
        tool_input = next(
            (
                block.input
                for block in response.content
                if block.type == "tool_use" and block.name == tool.name
            ),
            None,
        )
    return Reply(
        tool_input=tool_input,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        model=response.model,
    )


def require_every_field(schema: dict[str, Any]) -> dict[str, Any]:
    """Make Claude write every field, using null for "not in the document"."""
    definitions = {
        name: (
            {**definition, "required": list(definition["properties"])}
            if "properties" in definition
            else definition
        )
        for name, definition in schema.get("$defs", {}).items()
    }
    return {**schema, "$defs": definitions, "required": list(schema["properties"])}
