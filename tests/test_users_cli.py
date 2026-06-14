from datetime import datetime

import pytest
from app.cli.users import create_user, read_password, update_user
from app.models.auth import AuthSession, User
from app.repositories.auth import AbstractAuthRepository
from app.services.auth_security import verify_password


class FakeRepository(AbstractAuthRepository):
    def __init__(self, user: User | None = None) -> None:
        self.user = user
        self.saved_users: list[User] = []
        self.revoked_user_ids: list[int] = []

    async def _get_user_for_login(self, username: str) -> User | None:
        return self.user

    async def _get_user(self, username: str) -> User | None:
        return self.user

    async def _list_users(self) -> list[User]:
        return [self.user] if self.user is not None else []

    async def _add_user(self, user: User) -> User:
        self.saved_users.append(user)
        return user

    async def _save_user(self, user: User) -> User:
        self.saved_users.append(user)
        return user

    async def _add_session(self, session: AuthSession) -> AuthSession:
        return session

    async def _get_session(self, token_digest: str) -> AuthSession | None:
        return None

    async def _revoke_session(self, token_digest: str, now: datetime) -> None:
        pass

    async def _revoke_user_sessions(self, user_id: int, now: datetime) -> None:
        self.revoked_user_ids.append(user_id)


def test_read_password_uses_hidden_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter(["correct horse battery staple", "correct horse battery staple"])
    monkeypatch.setattr("app.cli.users.getpass.getpass", lambda prompt: next(answers))

    assert read_password() == "correct horse battery staple"


def test_read_password_rejects_confirmation_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter(["correct horse battery staple", "different password value"])
    monkeypatch.setattr("app.cli.users.getpass.getpass", lambda prompt: next(answers))

    with pytest.raises(ValueError, match="Passwords do not match"):
        read_password()


@pytest.mark.asyncio
async def test_create_user_hashes_password(monkeypatch: pytest.MonkeyPatch) -> None:
    repository = FakeRepository()
    monkeypatch.setattr("app.cli.users.read_password", lambda: "correct horse battery staple")

    await create_user(repository, "alice")

    assert repository.saved_users[0].username == "alice"
    assert verify_password("correct horse battery staple", repository.saved_users[0].password_hash)


@pytest.mark.asyncio
async def test_password_change_resets_lockout_and_revokes_sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    user = User(id=7, username="alice", password_hash="old", failed_login_attempts=4, lockout_count=2)
    repository = FakeRepository(user)
    monkeypatch.setattr("app.cli.users.read_password", lambda: "new correct horse battery")

    await update_user(repository, user, "set-password")

    assert verify_password("new correct horse battery", user.password_hash)
    assert user.failed_login_attempts == 0
    assert user.lockout_count == 0
    assert user.locked_until is None
    assert repository.revoked_user_ids == [7]


@pytest.mark.asyncio
async def test_disabling_user_revokes_sessions() -> None:
    user = User(id=7, username="alice", password_hash="hash", is_active=True)
    repository = FakeRepository(user)

    await update_user(repository, user, "disable")

    assert user.is_active is False
    assert repository.revoked_user_ids == [7]
