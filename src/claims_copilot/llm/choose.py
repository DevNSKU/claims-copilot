from claims_copilot.config import Settings
from claims_copilot.llm.base import LLMProvider
from claims_copilot.llm.claude import ClaudeProvider
from claims_copilot.llm.demo import DemoProvider


def choose_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "claude":
        return ClaudeProvider(settings.claude_model)
    return DemoProvider()
