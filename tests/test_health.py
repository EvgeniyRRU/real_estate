from fastapi.testclient import TestClient

from app.db.session import get_db
from app.main import app


def test_ping_returns_liveness_status() -> None:
    response = TestClient(app).get("/api/v1/ping")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_ready_when_database_query_succeeds() -> None:
    class FakeSession:
        def execute(self, statement: object) -> None:
            return None

        def close(self) -> None:
            return None

    def override_get_db():
        yield FakeSession()

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).get("/api/v1/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_ready_returns_503_when_database_query_fails() -> None:
    class FakeSession:
        def execute(self, statement: object) -> None:
            raise RuntimeError("database unavailable")

        def close(self) -> None:
            return None

    def override_get_db():
        yield FakeSession()

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).get("/api/v1/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json() == {"detail": "Database is not ready"}
