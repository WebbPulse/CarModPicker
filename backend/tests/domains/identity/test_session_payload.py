"""The caller's own profile on identity token responses, so startup needs no `/users/me` read."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from webbpulse.identity import SessionPayloadHooks, merge_session_payload

from app.common.db.dynamo.users import OAuthAccount, OAuthAccountRepository, User, UserRepository
from app.domains.identity.identity_hooks import CarModPickerIdentityHooks
from tests.domains.users.test_totp_status import give_factor, make_user, read_me

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fastapi.testclient import TestClient

SECRET_MARKERS = ("password", "secret", "token", "stripe_customer_id")


class BrokenOAuthAccounts(OAuthAccountRepository):
    """An OAuth link store whose every batched read fails."""

    def list_by_users(self, user_ids: Any) -> Any:
        """Fail the way a throttled store does."""
        msg = "store unavailable"
        raise RuntimeError(msg)


def loaded_row(user: User) -> Mapping[str, Any]:
    """The row as an identity flow loads it before calling the payload hook.

    Args:
        user: The stored user.

    Returns:
        The mapping the package passes to `session_payload`.
    """
    row = CarModPickerIdentityHooks().load_user_by_id(str(user.id))
    assert row is not None
    return row


def test_the_package_recognises_the_hook() -> None:
    """The package calls the hook only when the structural check passes."""
    assert isinstance(CarModPickerIdentityHooks(), SessionPayloadHooks)


def test_the_profile_is_what_users_me_answers(client: TestClient, db_session: Any) -> None:
    """The embedded profile and the read it replaces are the same document."""
    user = make_user("payload_owner")
    give_factor(user.id, activated=True)
    OAuthAccountRepository().create_link(
        OAuthAccount(user_id=user.id, provider="google", provider_account_id="google-1", email=user.email)
    )

    payload = CarModPickerIdentityHooks().session_payload(loaded_row(user))

    assert payload is not None
    profile = payload.get("user")
    assert isinstance(profile, dict)
    assert profile == read_me(client, user)
    assert profile["totp_enabled"] is True
    assert isinstance(profile["oauth_accounts"], list)
    assert len(profile["oauth_accounts"]) == 1


def test_the_payload_carries_only_the_caller_and_nothing_secret(db_session: Any) -> None:
    """Another user's data and server-only attributes never reach the token response."""
    other = make_user("payload_other")
    user = UserRepository().create_user(
        User(
            username="payload_paying",
            email="payload_paying@example.com",
            email_verified=True,
            stripe_customer_id="cus_private",
        )
    )

    payload = CarModPickerIdentityHooks().session_payload(loaded_row(user))

    assert payload is not None
    assert set(payload) == {"user"}
    profile = payload.get("user")
    assert isinstance(profile, dict)
    assert profile["id"] == str(user.id)
    assert not [key for key in profile if any(marker in key for marker in SECRET_MARKERS)]
    assert "cus_private" not in str(profile)
    assert other.username not in str(profile)
    body = merge_session_payload({"access_token": "a", "token_type": "bearer", "expires_in": 900}, payload)
    assert body["user"] == profile


@pytest.mark.parametrize("flags", [{"disabled": True}, {"email_verified": False}, {"deleted": True}])
def test_an_account_that_may_not_read_its_profile_gets_no_payload(flags: dict[str, bool], dynamo_tables: Any) -> None:
    """The token response never shows a profile the profile route would withhold."""
    name = f"payload_{uuid4().hex[:8]}"
    attributes: dict[str, Any] = {"username": name, "email": f"{name}@example.com", "email_verified": True, **flags}
    row = User(**attributes).model_dump(mode="json")

    assert CarModPickerIdentityHooks().session_payload(row) is None


def test_a_store_failure_is_logged_and_never_raised(db_session: Any, caplog: pytest.LogCaptureFixture) -> None:
    """Raising on a refresh revokes the session, so a failed read costs only the payload."""
    user = make_user("payload_broken")
    hooks = CarModPickerIdentityHooks(oauth_accounts=BrokenOAuthAccounts())

    with caplog.at_level(logging.ERROR):
        assert hooks.session_payload(loaded_row(user)) is None

    assert "session payload unavailable" in caplog.text


def test_a_malformed_row_is_answered_without_a_payload() -> None:
    """A row the model refuses gets the same treatment as a failed read."""
    assert CarModPickerIdentityHooks().session_payload({"id": "not-a-uuid"}) is None
