from fastapi import FastAPI

from claims_copilot import __version__
from claims_copilot.api import claims
from claims_copilot.api.problems import add_problem_handlers
from claims_copilot.config import Settings
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_engine, make_session_factory


def create_app() -> FastAPI:
    app = FastAPI(title="Claims Copilot", version=__version__)
    engine = make_engine(Settings().database_url)
    app.state.claim_repository = PostgresClaimRepository(make_session_factory(engine))
    add_problem_handlers(app)
    app.include_router(claims.router)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
