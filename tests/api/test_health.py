from fastapi.testclient import TestClient

from claims_copilot.db.session import make_engine
from claims_copilot.main import create_app


def test_health_is_503_when_the_database_is_down() -> None:
    app = create_app()
    app.state.engine = make_engine("postgresql+psycopg://claims:claims@127.0.0.1:1/claims")

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "service_unavailable"
    assert response.json()["detail"] == "The database is not reachable."
