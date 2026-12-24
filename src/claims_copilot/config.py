from pathlib import Path
from typing import Literal, Self

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://claims@localhost:5433/claims"
    postgres_password: SecretStr | None = None
    search_model: Path = Path("models/bge-small-en-v1.5")
    llm_provider: Literal["demo", "claude", "bedrock"] = "demo"
    claude_model: str = "claude-opus-5-6"
    bedrock_model: str = "global.anthropic.claude-opus-5-6"

    @model_validator(mode="after")
    def add_database_password(self) -> Self:
        url = make_url(self.database_url)
        if self.postgres_password and url.password is None:
            url = url.set(password=self.postgres_password.get_secret_value())
            self.database_url = url.render_as_string(hide_password=False)
        return self
