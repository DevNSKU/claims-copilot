from fastapi.testclient import TestClient
from sqlalchemy import Engine

from claims_copilot.main import create_app


def test_health_is_ok_when_the_database_answers(engine: Engine) -> None:
    app = create_app()
    app.state.engine = engine

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
