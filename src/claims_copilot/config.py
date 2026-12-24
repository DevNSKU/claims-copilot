from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://claims:claims@localhost:5433/claims"
    search_model: Path = Path("models/bge-small-en-v1.5")
    llm_provider: Literal["demo", "claude", "bedrock"] = "demo"
    claude_model: str = "claude-opus-5-6"
    bedrock_model: str = "global.anthropic.claude-opus-5-6"
