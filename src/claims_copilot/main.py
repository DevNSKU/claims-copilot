from fastapi import FastAPI

from claims_copilot import __version__
from claims_copilot.api import claims
from claims_copilot.api.problems import add_problem_handlers
from claims_copilot.db.repositories import InMemoryClaimRepository


def create_app() -> FastAPI:
    app = FastAPI(title="Claims Copilot", version=__version__)
    app.state.claim_repository = InMemoryClaimRepository()
    add_problem_handlers(app)
    app.include_router(claims.router)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
