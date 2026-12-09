"""Covers password hashing, verification and access token minting in the auth dependency."""

from datetime import datetime, timedelta, timezone

import jwt

from app.common.api.dependencies.auth import (
    ALGORITHM,
    PRICE_ALERT_UNSUBSCRIBE_AUDIENCE,
    create_access_token,
    get_password_hash,
    verify_password,
)
from app.common.core.config import settings


def test_get_password_hash() -> None:
    """Hashing returns a string that is not the plaintext password."""
    password = "testpassword"
    hashed_password = get_password_hash(password)
    assert hashed_password is not None
    assert isinstance(hashed_password, str)
    assert hashed_password != password


def test_verify_password_correct() -> None:
    """The correct password verifies against its own hash."""
    password = "testpassword123"
    hashed_password = get_password_hash(password)
    assert verify_password(password, hashed_password) is True


def test_verify_password_incorrect() -> None:
    """A wrong password does not verify against the hash."""
    password = "testpassword123"
    wrong_password = "wrongpassword"
    hashed_password = get_password_hash(password)
    assert verify_password(wrong_password, hashed_password) is False


def test_verify_password_with_different_hashes() -> None:
    """Hashing is salted, and both hashes verify the same password."""
    password = "anotherpassword"
    hashed1 = get_password_hash(password)
    hashed2 = get_password_hash(password)
    assert hashed1 != hashed2
    assert verify_password(password, hashed1) is True
    assert verify_password(password, hashed2) is True


def test_create_access_token() -> None:
    """An access token carries the subject and expires at the configured horizon."""
    data = {"sub": "testuser"}
    token = create_access_token(data)
    assert token is not None
    assert isinstance(token, str)

    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM], audience=PRICE_ALERT_UNSUBSCRIBE_AUDIENCE)
    assert payload["sub"] == "testuser"
    assert "exp" in payload

    expected_exp_datetime = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    actual_exp_datetime = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    assert abs((expected_exp_datetime - actual_exp_datetime).total_seconds()) < 5


def test_create_access_token_custom_expiry() -> None:
    """An explicit expiry delta sets the token's expiry."""
    data = {"sub": "testuser_custom_exp"}
    custom_delta = timedelta(minutes=10)
    token = create_access_token(data, expires_delta=custom_delta)

    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM], audience=PRICE_ALERT_UNSUBSCRIBE_AUDIENCE)
    assert payload["sub"] == "testuser_custom_exp"

    expected_exp_datetime = datetime.now(timezone.utc) + custom_delta
    actual_exp_datetime = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    assert abs((expected_exp_datetime - actual_exp_datetime).total_seconds()) < 5


def test_verify_password_with_no_stored_hash() -> None:
    """An OAuth-only account has no password at all. False, never an exception."""
    assert verify_password("anything", None) is False
    assert verify_password("anything", "") is False


def test_verify_password_with_a_corrupt_stored_hash() -> None:
    """A stored value that is not a parseable bcrypt hash is a failed login, not a 500."""
    assert verify_password("anything", "not-a-bcrypt-hash") is False
