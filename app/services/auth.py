"""
Authentication business logic for login, session validation, and logout.

The service keeps HTTP concerns outside the authentication domain. It coordinates
password verification, persistent lockout state, opaque bearer-token issuance,
session validation, and revocation through an abstract persistence boundary.

Login failures intentionally return one indistinguishable result for unknown,
disabled, locked, and incorrectly authenticated users. Unknown or unavailable
users also perform a dummy password verification to reduce username-enumeration
information exposed through response timing.
"""

from datetime import UTC, datetime, timedelta

from app.models.auth import AuthSession
from app.repositories.auth import AbstractAuthRepository
from app.schemas.auth import AuthenticatedSession, CurrentUserRead, TokenRead
from app.services.auth_security import (
    generate_token,
    hash_token,
    lockout_duration,
    normalize_username,
    password_hash,
    verify_password,
)

DUMMY_PASSWORD_HASH = password_hash.hash("dummy password used for timing")
SESSION_LIFETIME = timedelta(days=7)
FAILURES_PER_LOCKOUT = 5


class AuthService:
    """
    Coordinate authentication policy and persistence operations.

    The service issues raw bearer tokens only to authenticated callers and stores
    only their SHA-256 digests. It also owns failed-login accounting and resets
    lockout state after a successful login.

    Args:
        repository: Persistence boundary used to load users, save lockout state,
            and manage authentication sessions.

    """

    def __init__(self, repository: AbstractAuthRepository) -> None:
        """
        Initialize the authentication service.

        Args:
            repository: Persistence boundary for users and authentication sessions.

        """
        self._repository = repository

    async def login(self, username: str, password: str) -> TokenRead | None:
        """
        Authenticate credentials and issue a new opaque bearer token.

        Usernames are normalized before lookup. The repository locks a matching
        user during processing so concurrent failed attempts cannot overwrite
        each other's lockout updates. Unknown, disabled, currently locked, and
        incorrectly authenticated users all produce the same ``None`` result.

        Each incorrect password increments the persistent failed-attempt count.
        Reaching ``FAILURES_PER_LOCKOUT`` resets that count and applies the next
        escalating lockout duration. A successful login clears all lockout state,
        creates a seven-day session, stores only the token digest, and returns the
        raw token once to the caller.

        Args:
            username: User-supplied username, which may require normalization.
            password: Plaintext password supplied for this login attempt.

        Returns:
            A newly issued bearer token and expiry time when authentication
            succeeds, or ``None`` for every authentication failure.

        """
        try:
            normalized = normalize_username(username)
        except ValueError:
            normalized = ""
        user = await self._repository.get_user_for_login(normalized)
        now = datetime.now(UTC)
        if user is None:
            verify_password(password, DUMMY_PASSWORD_HASH)
            return None
        if not user.is_active or (user.locked_until is not None and user.locked_until > now):
            verify_password(password, DUMMY_PASSWORD_HASH)
            return None
        if not verify_password(password, user.password_hash):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= FAILURES_PER_LOCKOUT:
                user.failed_login_attempts = 0
                user.lockout_count += 1
                user.locked_until = now + lockout_duration(user.lockout_count)
            await self._repository.save_user(user)
            return None

        user.failed_login_attempts = 0
        user.lockout_count = 0
        user.locked_until = None
        await self._repository.save_user(user)
        token = generate_token()
        expires_at = now + SESSION_LIFETIME
        await self._repository.add_session(
            AuthSession(user_id=user.id, token_digest=hash_token(token), expires_at=expires_at)
        )
        return TokenRead(access_token=token, expires_at=expires_at)

    async def authenticate(self, token: str) -> AuthenticatedSession | None:
        """
        Validate a bearer token and return its active authenticated session.

        The raw token is hashed before repository lookup. Sessions are rejected
        when they do not exist, were revoked, have expired, or belong to a
        disabled user. Expired sessions are not automatically deleted or marked
        revoked by this operation.

        Args:
            token: Raw opaque bearer token presented by a client.

        Returns:
            The authenticated user and raw token for a valid active session, or
            ``None`` when the token cannot authenticate a request.

        """
        session = await self._repository.get_session(hash_token(token))
        now = datetime.now(UTC)
        if session is None or session.revoked_at is not None or session.expires_at <= now or not session.user.is_active:
            return None
        return AuthenticatedSession(
            token=token, user=CurrentUserRead(id=session.user.id, username=session.user.username)
        )

    async def logout(self, token: str) -> None:
        """
        Revoke the authentication session identified by a bearer token.

        The raw token is converted to its digest before reaching persistence.
        Revoking an unknown or already revoked session is a successful no-op.

        Args:
            token: Raw opaque bearer token presented by the client logging out.

        """
        await self._repository.revoke_session(hash_token(token), datetime.now(UTC))
