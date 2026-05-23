# FastAPI Project Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a FastAPI service with Kubernetes probe endpoints, image upload to disk, and PostgreSQL metadata persistence through SQLAlchemy.

**Architecture:** The service lives under `app/` with nested routers: root API router, v1 router, health router, and upload router. Configuration is environment-driven, SQLAlchemy owns database session creation, and a small upload service writes files before persisting metadata.

**Tech Stack:** FastAPI, Pydantic Settings, SQLAlchemy 2.x, PostgreSQL driver, pytest, FastAPI TestClient, Make.

---

### Task 1: Project Dependencies And Test Harness

**Files:**
- Modify: `pyproject.toml`
- Create: `tests/conftest.py`
- Create: `tests/test_health.py`

- [ ] **Step 1: Add failing health tests**

```python
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_ping_returns_liveness_status() -> None:
    response = client.get("/api/v1/ping")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_health.py -v`
Expected: FAIL because `app.main` does not exist.

- [ ] **Step 3: Add dependencies**

Add FastAPI, SQLAlchemy, PostgreSQL driver, Pydantic settings, multipart support, and pytest dependencies to `pyproject.toml`.

- [ ] **Step 4: Add minimal app and router code**

Create `app/main.py`, `app/api/router.py`, `app/api/v1/router.py`, and `app/api/v1/health.py` with `/api/v1/ping`.

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_health.py -v`
Expected: PASS.

### Task 2: Database Configuration And Readiness

**Files:**
- Create: `app/core/config.py`
- Create: `app/db/session.py`
- Create: `tests/test_health.py`

- [ ] **Step 1: Add failing readiness tests**

```python
from fastapi.testclient import TestClient

from app.db.session import get_db
from app.main import app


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_health.py -v`
Expected: FAIL because `/api/v1/ready` and `get_db` do not exist.

- [ ] **Step 3: Add settings and SQLAlchemy session**

Create settings with `DATABASE_URL` and `UPLOAD_DIR`. Create SQLAlchemy engine, session factory, and `get_db` dependency.

- [ ] **Step 4: Implement ready endpoint**

Use an `Annotated[Session, Depends(get_db)]` dependency and `text("SELECT 1")`. Return 503 when execution fails.

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_health.py -v`
Expected: PASS.

### Task 3: Upload Model And Endpoint

**Files:**
- Create: `app/models/base.py`
- Create: `app/models/upload.py`
- Create: `app/schemas/upload.py`
- Create: `app/services/uploads.py`
- Create: `app/api/v1/uploads.py`
- Modify: `app/api/v1/router.py`
- Create: `tests/test_upload.py`

- [ ] **Step 1: Add failing upload tests**

```python
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.v1.uploads import get_upload_service
from app.main import app


def test_upload_stores_image_and_returns_metadata(tmp_path: Path) -> None:
    class FakeService:
        def save(self, file):
            return {
                "id": 1,
                "original_filename": "avatar.png",
                "stored_filename": "stored-avatar.png",
                "file_path": str(tmp_path / "stored-avatar.png"),
                "content_type": "image/png",
                "size_bytes": 8,
                "created_at": "2026-05-23T00:00:00Z",
            }

    app.dependency_overrides[get_upload_service] = lambda: FakeService()
    try:
        response = TestClient(app).post(
            "/api/v1/upload",
            files={"file": ("avatar.png", b"\x89PNGdata", "image/png")},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 201
    assert response.json()["original_filename"] == "avatar.png"
    assert response.json()["content_type"] == "image/png"
    assert response.json()["size_bytes"] == 8


def test_upload_rejects_non_image_file() -> None:
    response = TestClient(app).post(
        "/api/v1/upload",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )

    assert response.status_code == 415
    assert response.json() == {"detail": "Only image uploads are supported"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_upload.py -v`
Expected: FAIL because upload router and service do not exist.

- [ ] **Step 3: Implement upload model, schema, service, and endpoint**

Create the upload SQLAlchemy model, Pydantic response schema, service that writes bytes to `UPLOAD_DIR`, and `POST /api/v1/upload`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_upload.py -v`
Expected: PASS.

### Task 4: Make Command And Final Verification

**Files:**
- Create: `Makefile`
- Modify: `pyproject.toml`
- Modify: `README.md`

- [ ] **Step 1: Add FastAPI entrypoint and make command**

Set `[tool.fastapi] entrypoint = "app.main:app"` and create `make web` using `fastapi dev`.

- [ ] **Step 2: Document local run requirements**

Document `DATABASE_URL`, `UPLOAD_DIR`, and `make web` in `README.md`.

- [ ] **Step 3: Run full test suite**

Run: `pytest -v`
Expected: PASS.

- [ ] **Step 4: Compile Python files**

Run: `python -m compileall app main.py`
Expected: all files compile successfully.
