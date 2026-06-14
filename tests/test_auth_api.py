from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.auth import get_auth_service
from app.api.v1.dependencies import get_current_session
from app.main import app
from app.schemas.auth import AuthenticatedSession, CurrentUserRead, TokenRead


NOW = datetime.now(UTC)


class FakeAuthService:
    async def login(self, username: str, password: str) -> TokenRead | None:
        if username == "alice" and password == "correct horse battery staple":
            return TokenRead(access_token="raw-token", expires_at=NOW + timedelta(days=7))
        return None

    async def logout(self, token: str) -> None:
        assert token == "raw-token"


@pytest.mark.asyncio
async def test_login_returns_bearer_token_and_generic_failure() -> None:
    app.dependency_overrides[get_auth_service] = lambda: FakeAuthService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            success = await client.post(
                "/api/v1/auth/token",
                data={"username": "alice", "password": "correct horse battery staple"},
            )
            failure = await client.post(
                "/api/v1/auth/token",
                data={"username": "alice", "password": "wrong password"},
            )
    finally:
        app.dependency_overrides.clear()

    assert success.status_code == 200
    assert success.json()["access_token"] == "raw-token"
    assert success.json()["token_type"] == "bearer"
    assert failure.status_code == 401
    assert failure.json() == {"detail": "Incorrect username or password"}
    assert failure.headers["www-authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_me_logout_and_business_routes_require_bearer_authentication() -> None:
    current = AuthenticatedSession(
        token="raw-token",
        user=CurrentUserRead(id=1, username="alice"),
    )
    app.dependency_overrides[get_current_session] = lambda: current
    app.dependency_overrides[get_auth_service] = lambda: FakeAuthService()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            me = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer raw-token"})
            logout = await client.post("/api/v1/auth/logout", headers={"Authorization": "Bearer raw-token"})
    finally:
        app.dependency_overrides.clear()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        protected = await client.get("/api/v1/real-estates")
        ping = await client.get("/api/v1/ping")

    assert me.json() == {"id": 1, "username": "alice"}
    assert logout.status_code == 204
    assert protected.status_code == 401
    assert protected.headers["www-authenticate"] == "Bearer"
    assert ping.status_code == 200
