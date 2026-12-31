from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from claims_copilot import __version__
from claims_copilot.api import claims, health, policies, review
from claims_copilot.api.problems import add_problem_handlers
from claims_copilot.config import Settings
from claims_copilot.db.assessments import AssessmentStore
from claims_copilot.db.policies import PostgresPolicyRepository
from claims_copilot.db.repositories import PostgresClaimRepository
from claims_copilot.db.session import make_engine, make_session_factory
from claims_copilot.db.users import PostgresUserStore
from claims_copilot.llm.choose import choose_provider
from claims_copilot.logs import log_request, set_up_logs
from claims_copilot.rag.embed import load_embedder
from claims_copilot.rag.search import PostgresClauseSearch
from claims_copilot.web import admin, pages

STATIC = Path(pages.__file__).parent / "static"


def create_app() -> FastAPI:
    set_up_logs()
    app = FastAPI(title="Claims Copilot", version=__version__)
    settings = Settings()
    engine = make_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    sessions = make_session_factory(engine)
    app.state.claim_repository = PostgresClaimRepository(sessions)
    app.state.policy_repository = PostgresPolicyRepository(sessions)
    app.state.clause_search = PostgresClauseSearch(sessions, load_embedder(settings.search_model))
    app.state.assessments = AssessmentStore(sessions)
    app.state.user_store = PostgresUserStore(sessions)
    app.state.llm_provider = choose_provider(settings)
    app.state.error_page = pages.error_page
    add_problem_handlers(app)
    app.add_exception_handler(pages.SignInNeeded, pages.ask_to_sign_in)
    app.middleware("http")(log_request)
    app.include_router(claims.router)
    app.include_router(review.router)
    app.include_router(policies.router)
    app.include_router(health.router)
    app.include_router(pages.router)
    app.include_router(admin.router)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
