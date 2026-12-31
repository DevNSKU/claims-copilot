from claims_copilot.config import Settings
from claims_copilot.llm.base import LLMProvider
from claims_copilot.llm.claude import BedrockProvider, ClaudeProvider
from claims_copilot.llm.demo import DemoProvider
from claims_copilot.llm.ollama import OllamaProvider


def choose_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "claude":
        return ClaudeProvider(settings.claude_model)
    if settings.llm_provider == "bedrock":
        return BedrockProvider(settings.bedrock_model)
    if settings.llm_provider == "ollama":
        return OllamaProvider(settings.ollama_model, settings.ollama_url, settings.ollama_context)
    return DemoProvider()
