from datetime import UTC, datetime, timedelta

import pytest
from app.models.auth import AuthSession, User
from app.repositories.auth import AbstractAuthRepository
from app.schemas.auth import TokenRead
from app.services.auth import AuthService
from app.services.auth_security import hash_password, hash_token


class FakeAuthRepository(AbstractAuthRepository):
    def __init__(self, user: User | None = None, session: AuthSession | None = None) -> None:
        self.user = user
        self.session = session
        self.saved_sessions: list[AuthSession] = []
        self.revoked_digests: list[str] = []

    async def _get_user_for_login(self, username: str) -> User | None:
        return self.user if self.user is not None and self.user.username == username else None

    async def _get_user(self, username: str) -> User | None:
        return self.user if self.user is not None and self.user.username == username else None

    async def _list_users(self) -> list[User]:
        return [self.user] if self.user is not None else []

    async def _add_user(self, user: User) -> User:
        self.user = user
        return user

    async def _save_user(self, user: User) -> User:
        return user

    async def _add_session(self, session: AuthSession) -> AuthSession:
        self.saved_sessions.append(session)
        return session

    async def _get_session(self, token_digest: str) -> AuthSession | None:
        return self.session if self.session is not None and self.session.token_digest == token_digest else None

    async def _revoke_session(self, token_digest: str, now: datetime) -> None:
        self.revoked_digests.append(token_digest)

    async def _revoke_user_sessions(self, user_id: int, now: datetime) -> None:
        pass


@pytest.mark.asyncio
async def test_login_stores_only_token_digest_and_resets_failures() -> None:
    user = User(
        id=7,
        username="alice",
        password_hash=hash_password("correct horse battery staple"),
        is_active=True,
        failed_login_attempts=3,
        lockout_count=2,
    )
    repository = FakeAuthRepository(user=user)

    token = await AuthService(repository).login("ALICE", "correct horse battery staple")

    assert isinstance(token, TokenRead)
    assert user.failed_login_attempts == 0
    assert user.lockout_count == 0
    assert repository.saved_sessions[0].token_digest == hash_token(token.access_token)
    assert token.access_token not in repository.saved_sessions[0].token_digest


@pytest.mark.asyncio
async def test_fifth_failed_login_locks_user_for_first_escalation() -> None:
    user = User(
        id=7,
        username="alice",
        password_hash=hash_password("correct horse battery staple"),
        is_active=True,
        failed_login_attempts=4,
        lockout_count=0,
    )
    repository = FakeAuthRepository(user=user)
    before = datetime.now(UTC)

    token = await AuthService(repository).login("alice", "incorrect password")

    assert token is None
    assert user.failed_login_attempts == 0
    assert user.lockout_count == 1
    assert user.locked_until is not None
    assert before + timedelta(minutes=1) <= user.locked_until <= datetime.now(UTC) + timedelta(minutes=1)


@pytest.mark.asyncio
async def test_authenticate_rejects_revoked_expired_and_disabled_sessions() -> None:
    user = User(id=7, username="alice", password_hash="hash", is_active=True)
    session = AuthSession(
        user_id=7,
        token_digest=hash_token("token"),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        user=user,
    )
    repository = FakeAuthRepository(session=session)
    service = AuthService(repository)

    authenticated = await service.authenticate("token")

    assert authenticated is not None
    assert authenticated.user.username == "alice"

    session.revoked_at = datetime.now(UTC)
    assert await service.authenticate("token") is None
    session.revoked_at = None
    session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert await service.authenticate("token") is None
    session.expires_at = datetime.now(UTC) + timedelta(days=1)
    user.is_active = False
    assert await service.authenticate("token") is None


@pytest.mark.asyncio
async def test_logout_revokes_digest_not_raw_token() -> None:
    repository = FakeAuthRepository()

    await AuthService(repository).logout("raw-token")

    assert repository.revoked_digests == [hash_token("raw-token")]
