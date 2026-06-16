from datetime import UTC, datetime

import pytest

from app.models.auth import AuthSession, User
from app.repositories.auth import AbstractAuthRepository


class RecordingAuthRepository(AbstractAuthRepository):
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def _get_user_for_login(self, username: str) -> User | None:
        self.calls.append(("get_user_for_login", username))
        return None

    async def _get_user(self, username: str) -> User | None:
        self.calls.append(("get_user", username))
        return None

    async def _list_users(self) -> list[User]:
        self.calls.append(("list_users",))
        return []

    async def _add_user(self, user: User) -> User:
        self.calls.append(("add_user", user))
        return user

    async def _save_user(self, user: User) -> User:
        self.calls.append(("save_user", user))
        return user

    async def _add_session(self, session: AuthSession) -> AuthSession:
        self.calls.append(("add_session", session))
        return session

    async def _get_session(self, token_digest: str) -> AuthSession | None:
        self.calls.append(("get_session", token_digest))
        return None

    async def _revoke_session(self, token_digest: str, now: datetime) -> None:
        self.calls.append(("revoke_session", token_digest, now))

    async def _revoke_user_sessions(self, user_id: int, now: datetime) -> None:
        self.calls.append(("revoke_user_sessions", user_id, now))


@pytest.mark.asyncio
async def test_abstract_auth_repository_public_methods_delegate_to_implementations() -> None:
    repository = RecordingAuthRepository()
    user = User(username="alice", password_hash="hash")
    session = AuthSession(user_id=7, token_digest="digest", expires_at=datetime.now(UTC))
    now = datetime.now(UTC)

    await repository.get_user_for_login("alice")
    await repository.get_user("alice")
    await repository.list_users()
    await repository.add_user(user)
    await repository.save_user(user)
    await repository.add_session(session)
    await repository.get_session("digest")
    await repository.revoke_session("digest", now)
    await repository.revoke_user_sessions(7, now)

    assert repository.calls == [
        ("get_user_for_login", "alice"),
        ("get_user", "alice"),
        ("list_users",),
        ("add_user", user),
        ("save_user", user),
        ("add_session", session),
        ("get_session", "digest"),
        ("revoke_session", "digest", now),
        ("revoke_user_sessions", 7, now),
    ]
