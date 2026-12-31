from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    postgres_password: SecretStr | None = None
    search_model: Path = Path("models/bge-small-en-v1.5")
    llm_provider: Literal["demo", "ollama", "claude", "bedrock"] = "demo"
    ollama_model: str = "phi4"
    ollama_url: str = "http://localhost:11434"
    ollama_context: int = Field(default=8192, ge=2048)
    claude_model: str = "claude-opus-5-6"
    bedrock_model: str = "global.anthropic.claude-opus-5-6"

    @model_validator(mode="after")
    def add_database_password(self) -> Self:
        password = self.postgres_password.get_secret_value() if self.postgres_password else None
        if self.database_url:
            url = make_url(self.database_url)
            url = url.set(password=url.password or password)
        else:
            url = URL.create(
                "postgresql+psycopg",
                username="claims",
                password=password,
                host="localhost",
                port=5433,
                database="claims",
            )
        self.database_url = url.render_as_string(hide_password=False)
        return self
