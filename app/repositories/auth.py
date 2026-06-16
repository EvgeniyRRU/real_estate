"""
Authentication persistence abstractions and SQLAlchemy implementation.

This module defines the persistence boundary used by authentication services and
operator commands. Callers depend on :class:`AbstractAuthRepository`, while the
FastAPI and CLI composition roots construct :class:`SqlAlchemyAuthRepository`.

Authentication writes commit before returning so lockout counters, session
creation, and revocation become visible to subsequent requests immediately.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from sqlalchemy import select, update
from sqlalchemy.orm import selectinload

from app.models.auth import AuthSession, User

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession


class AbstractAuthRepository(ABC):
    """
    Persistence boundary for authentication users and sessions.

    Public methods provide a stable interface for authentication services and
    operator commands. Implementations supply the protected methods, allowing
    business logic and tests to use alternate persistence mechanisms without
    depending on SQLAlchemy.
    """

    async def get_user_for_login(self, username: str) -> User | None:
        """
        Load and lock a user while processing a login attempt.

        Implementations must prevent concurrent login attempts from losing
        failed-attempt or lockout updates for the same user.

        Args:
            username: Normalized, case-insensitive username to load.

        Returns:
            The locked user, or ``None`` when no matching user exists.

        """
        return await self._get_user_for_login(username)

    async def get_user(self, username: str) -> User | None:
        """
        Load a user for operator-management actions.

        Args:
            username: Normalized, case-insensitive username to load.

        Returns:
            The matching user, or ``None`` when the username does not exist.

        """
        return await self._get_user(username)

    async def list_users(self) -> list[User]:
        """
        List all users in deterministic username order.

        Returns:
            All persisted users ordered by normalized username.

        """
        return await self._list_users()

    async def add_user(self, user: User) -> User:
        """
        Persist a new user and make generated fields available.

        Args:
            user: New user with a normalized username and hashed password.

        Returns:
            The persisted and refreshed user.

        """
        return await self._add_user(user)

    async def save_user(self, user: User) -> User:
        """
        Persist changes to an existing user.

        Args:
            user: User containing updated credentials, status, or lockout state.

        Returns:
            The persisted and refreshed user.

        """
        return await self._save_user(user)

    async def add_session(self, session: AuthSession) -> AuthSession:
        """
        Persist a newly issued authentication session.

        Args:
            session: Session containing only the digest of the raw bearer token.

        Returns:
            The persisted authentication session.

        """
        return await self._add_session(session)

    async def get_session(self, token_digest: str) -> AuthSession | None:
        """
        Load a session and its user by bearer-token digest.

        Args:
            token_digest: SHA-256 digest of the bearer token presented by a client.

        Returns:
            The matching session with its user loaded, or ``None``.

        """
        return await self._get_session(token_digest)

    async def revoke_session(self, token_digest: str, now: datetime) -> None:
        """
        Revoke one active session.

        Revoking an unknown or already revoked digest is a successful no-op.

        Args:
            token_digest: SHA-256 digest identifying the session.
            now: Time to store as the session revocation timestamp.

        """
        await self._revoke_session(token_digest, now)

    async def revoke_user_sessions(self, user_id: int, now: datetime) -> None:
        """
        Revoke every active session belonging to a user.

        Args:
            user_id: Identifier of the user whose sessions must be revoked.
            now: Time to store as the sessions' revocation timestamp.

        """
        await self._revoke_user_sessions(user_id, now)

    @abstractmethod
    async def _get_user_for_login(self, username: str) -> User | None:
        """Implement locked user loading for login processing."""

    @abstractmethod
    async def _get_user(self, username: str) -> User | None:
        """Implement user loading for operator actions."""

    @abstractmethod
    async def _list_users(self) -> list[User]:
        """Implement deterministic user listing."""

    @abstractmethod
    async def _add_user(self, user: User) -> User:
        """Implement new-user persistence."""

    @abstractmethod
    async def _save_user(self, user: User) -> User:
        """Implement existing-user persistence."""

    @abstractmethod
    async def _add_session(self, session: AuthSession) -> AuthSession:
        """Implement session persistence."""

    @abstractmethod
    async def _get_session(self, token_digest: str) -> AuthSession | None:
        """Implement session loading by token digest."""

    @abstractmethod
    async def _revoke_session(self, token_digest: str, now: datetime) -> None:
        """Implement revocation of one active session."""

    @abstractmethod
    async def _revoke_user_sessions(self, user_id: int, now: datetime) -> None:
        """Implement revocation of every active session for a user."""


class SqlAlchemyAuthRepository(AbstractAuthRepository):
    """
    SQLAlchemy-backed authentication repository.

    Args:
        db: Asynchronous SQLAlchemy session used for all persistence operations.

    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def _get_user_for_login(self, username: str) -> User | None:
        return await self._db.scalar(select(User).where(User.username == username).with_for_update())

    async def _get_user(self, username: str) -> User | None:
        return await self._db.scalar(select(User).where(User.username == username))

    async def _list_users(self) -> list[User]:
        return list(await self._db.scalars(select(User).order_by(User.username)))

    async def _add_user(self, user: User) -> User:
        self._db.add(user)
        await self._db.commit()
        await self._db.refresh(user)
        return user

    async def _save_user(self, user: User) -> User:
        await self._db.commit()
        await self._db.refresh(user)
        return user

    async def _add_session(self, session: AuthSession) -> AuthSession:
        self._db.add(session)
        await self._db.commit()
        return session

    async def _get_session(self, token_digest: str) -> AuthSession | None:
        return await self._db.scalar(
            select(AuthSession).where(AuthSession.token_digest == token_digest).options(selectinload(AuthSession.user))
        )

    async def _revoke_session(self, token_digest: str, now: datetime) -> None:
        await self._db.execute(
            update(AuthSession)
            .where(AuthSession.token_digest == token_digest, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await self._db.commit()

    async def _revoke_user_sessions(self, user_id: int, now: datetime) -> None:
        await self._db.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await self._db.commit()
