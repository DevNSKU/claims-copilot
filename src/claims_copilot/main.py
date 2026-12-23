from fastapi import FastAPI

from claims_copilot import __version__
from claims_copilot.api import claims, health
from claims_copilot.api.problems import add_problem_handlers
from claims_copilot.config import Settings
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_engine, make_session_factory
from claims_copilot.llm.claude import ClaudeProvider


def create_app() -> FastAPI:
    app = FastAPI(title="Claims Copilot", version=__version__)
    settings = Settings()
    engine = make_engine(settings.database_url)
    app.state.engine = engine
    app.state.claim_repository = PostgresClaimRepository(make_session_factory(engine))
    app.state.llm_provider = ClaudeProvider(settings.claude_model)
    add_problem_handlers(app)
    app.include_router(claims.router)
    app.include_router(health.router)
    return app


app = create_app()
