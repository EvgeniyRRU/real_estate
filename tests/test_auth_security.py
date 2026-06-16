from datetime import UTC, datetime, timedelta

import pytest

from app.services.auth_security import (
    PasswordPolicyError,
    hash_password,
    hash_token,
    lockout_duration,
    normalize_username,
    validate_password,
    verify_password,
)


def test_password_hashes_and_verifies_without_storing_plaintext() -> None:
    password = "correct horse battery staple"

    password_hash = hash_password(password)

    assert password not in password_hash
    assert verify_password(password, password_hash)
    assert not verify_password("incorrect password", password_hash)


@pytest.mark.parametrize("password", ["short", " surrounded password ", "x" * 257])
def test_password_policy_rejects_invalid_passwords(password: str) -> None:
    with pytest.raises(PasswordPolicyError):
        validate_password(password)


def test_username_normalization_is_case_insensitive_and_conservative() -> None:
    assert normalize_username(" Alice.Smith ") == "alice.smith"

    with pytest.raises(ValueError):
        normalize_username("a")
    with pytest.raises(ValueError):
        normalize_username("alice@example.com")


def test_token_hash_is_deterministic_and_does_not_contain_token() -> None:
    token = "secret-session-token"

    digest = hash_token(token)

    assert digest == hash_token(token)
    assert token not in digest
    assert len(digest) == 64


@pytest.mark.parametrize(
    ("lockout_count", "expected"),
    [
        (1, timedelta(minutes=1)),
        (2, timedelta(minutes=5)),
        (3, timedelta(minutes=30)),
        (4, timedelta(hours=6)),
        (5, timedelta(hours=24)),
        (20, timedelta(hours=24)),
    ],
)
def test_lockout_duration_escalates_and_caps(lockout_count: int, expected: timedelta) -> None:
    assert lockout_duration(lockout_count) == expected
