import json
import logging

import pytest
import structlog
from httpx import ASGITransport, AsyncClient

from app.api.v1.image_processing import get_image_processing_service
from app.core.config import Settings
from app.core.logging import configure_logging
from app.main import app, lifespan


def test_configure_logging_renders_structlog_and_stdlib_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(
        Settings(
            LOG_FORMAT="json",
            SERVICE_NAME="diplome-test",
            ENVIRONMENT="test",
        )
    )

    structlog.get_logger("test.structlog").info("structured_event", answer=42)
    logging.getLogger("test.stdlib").warning("stdlib event")

    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert records[0]["event"] == "structured_event"
    assert records[0]["answer"] == 42
    assert records[0]["service"] == "diplome-test"
    assert records[0]["environment"] == "test"
    assert records[1]["event"] == "stdlib event"
    assert records[1]["logger"] == "test.stdlib"


@pytest.mark.asyncio
async def test_request_logging_accepts_request_id_and_excludes_query_string(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(Settings(LOG_FORMAT="json", ENVIRONMENT="test"))

    class FakeService:
        async def get_job(self, job_id: int) -> None:
            return None

    app.dependency_overrides[get_image_processing_service] = lambda: FakeService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get(
                "/api/v1/processing-jobs/999?token=secret",
                headers={"X-Request-ID": "caller-request-id"},
            )
    finally:
        app.dependency_overrides.clear()

    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    request_record = next(record for record in records if record.get("event") == "http_request_completed")
    assert response.headers["X-Request-ID"] == "caller-request-id"
    assert request_record["request_id"] == "caller-request-id"
    assert request_record["method"] == "GET"
    assert request_record["path"] == "/api/v1/processing-jobs/999"
    assert request_record["status_code"] == 404
    assert isinstance(request_record["duration_ms"], float)
    assert "secret" not in json.dumps(request_record)


@pytest.mark.asyncio
async def test_request_logging_generates_request_id_and_suppresses_successful_health_logs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(Settings(LOG_FORMAT="json", ENVIRONMENT="test"))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        response = await client.get("/api/v1/ping")

    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert response.headers["X-Request-ID"]
    assert not any(record.get("event") == "http_request_completed" for record in records)


@pytest.mark.asyncio
async def test_application_lifespan_logs_startup_and_shutdown() -> None:
    with structlog.testing.capture_logs() as logs:
        async with lifespan(app):
            pass

    assert [record["event"] for record in logs] == ["application_started", "application_stopped"]
