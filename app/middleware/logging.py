"""HTTP request correlation and structured access logging."""

from time import perf_counter
from uuid import uuid4

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = b"x-request-id"
MAX_REQUEST_ID_LENGTH = 128
ERROR_STATUS_CODE = 400
HEALTH_PATHS = {"/api/v1/ping", "/api/v1/ready"}

logger = structlog.get_logger(__name__)


def _request_id(scope: Scope) -> str:
    for name, value in scope["headers"]:
        if name.lower() != REQUEST_ID_HEADER:
            continue
        candidate = value.decode("ascii", errors="ignore")
        if candidate and len(candidate) <= MAX_REQUEST_ID_LENGTH and candidate.isprintable():
            return candidate
    return str(uuid4())


class RequestLoggingMiddleware:
    """Log one safe completion event per HTTP request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        structlog.contextvars.clear_contextvars()
        request_id = _request_id(scope)
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started_at = perf_counter()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER, request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            logger.exception(
                "http_request_failed",
                method=scope["method"],
                path=scope["path"],
                duration_ms=round((perf_counter() - started_at) * 1000, 3),
            )
            raise

        if status_code >= ERROR_STATUS_CODE or scope["path"] not in HEALTH_PATHS:
            logger.info(
                "http_request_completed",
                method=scope["method"],
                path=scope["path"],
                status_code=status_code,
                duration_ms=round((perf_counter() - started_at) * 1000, 3),
            )
