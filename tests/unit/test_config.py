import pytest
from sqlalchemy import make_url

from claims_copilot.config import Settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)


def test_the_code_has_no_database_password() -> None:
    assert make_url(Settings(_env_file=None).database_url).password is None


def test_the_password_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/word:1")
    assert make_url(Settings(_env_file=None).database_url).password == "p@ss/word:1"


def test_the_password_is_added_to_a_database_url_without_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "from-env")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://me@example.test/claims")
    url = make_url(Settings(_env_file=None).database_url)
    assert (url.host, url.password) == ("example.test", "from-env")


def test_a_password_in_the_database_url_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "from-env")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://me:from-url@example.test/claims")
    assert make_url(Settings(_env_file=None).database_url).password == "from-url"
