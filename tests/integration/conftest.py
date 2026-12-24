import os
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, make_url, text
from sqlalchemy.exc import OperationalError

from claims_copilot.config import Settings
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_engine, make_session_factory
from claims_copilot.db.tables import Base, UserRow
from claims_copilot.domain.models import ActorKind, Claim, ClaimStatus

from .factories import make_claim

ALEMBIC_INI = Path(__file__).parents[2] / "alembic.ini"
TEST_DATABASE = "claims_test"


def alembic_config(database_url: str) -> Config:
    config = Config(ALEMBIC_INI)
    config.attributes["database_url"] = database_url
    return config


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = make_url(Settings().database_url)
    admin = make_engine(url.render_as_string(hide_password=False))
    try:
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DATABASE}"))
            connection.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
    except OperationalError:
        if os.environ.get("CI"):
            raise
        pytest.skip("Cannot use PostgreSQL; check that it is running and .env has its password")
    finally:
        admin.dispose()

    test_url = url.set(database=TEST_DATABASE).render_as_string(hide_password=False)
    command.upgrade(alembic_config(test_url), "head")
    return test_url


@pytest.fixture
def engine(test_database_url: str) -> Iterator[Engine]:
    engine = make_engine(test_database_url)
    tables = ", ".join(Base.metadata.tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables}"))
    yield engine
    engine.dispose()


@pytest.fixture
def repository(engine: Engine) -> PostgresClaimRepository:
    return PostgresClaimRepository(make_session_factory(engine))


@pytest.fixture
def adjuster_id(engine: Engine) -> UUID:
    user = UserRow(id=uuid4(), username="a.rivera", display_name="Alex Rivera", role="adjuster")
    user_id = user.id
    with make_session_factory(engine).begin() as session:
        session.add(user)
    return user_id


@pytest.fixture
def proposed(repository: PostgresClaimRepository) -> Claim:
    claim = repository.add(make_claim())
    repository.change_status(claim.id, ClaimStatus.EXTRACTED, ActorKind.AI)
    proposed = repository.change_status(claim.id, ClaimStatus.PROPOSED, ActorKind.AI)
    assert proposed is not None
    return proposed
