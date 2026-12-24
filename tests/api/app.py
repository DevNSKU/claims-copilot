from uuid import uuid4

from fastapi import FastAPI

from claims_copilot.api.auth import current_user
from claims_copilot.api.claims import get_call_log
from claims_copilot.domain.models import User, UserRole
from claims_copilot.main import create_app

ADJUSTER = User(id=uuid4(), username="alex", display_name="Alex", role=UserRole.ADJUSTER)


class NoCallLog:
    def save_call(self, *_: object) -> None:
        pass


def signed_in_app(user: User = ADJUSTER) -> FastAPI:
    app = create_app()
    app.dependency_overrides[current_user] = lambda: user
    app.dependency_overrides[get_call_log] = NoCallLog
    return app
