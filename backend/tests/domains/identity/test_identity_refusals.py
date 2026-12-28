"""A barred account is refused as a login refusal at every door past the password form.

webbpulse 0.250.0 turns the `AuthenticationRefused` this product's `may_authenticate` raises
into `LoginRejected`, so the routes answer 401 with the refusal's own code.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.identity import (
    IdentitySettings,
    IdentityStores,
    InMemoryCredentialStore,
    InMemoryRefreshTokenStore,
    LoginRejected,
    TokenService,
)
from webbpulse.identity.flows import IdentityFlows
from webbpulse.identity.passkeys import AssertionResult, PasskeyService
from webbpulse.testing import FakeKms

from app.common.db.dynamo.users import UserRepository
from app.domains.identity.identity_hooks import REFUSAL_MESSAGE, CarModPickerIdentityHooks
from tests.domains.identity.test_identity_row5 import AUDIENCE, ISSUER, KEY_ARN
from tests.domains.identity.test_identity_row5 import fake_ses as _fake_ses
from tests.domains.identity.test_identity_row5 import identity_app as _identity_app
from tests.domains.identity.test_identity_row5 import identity_env as _identity_env
from tests.domains.identity.test_identity_row5 import identity_tables as _identity_tables
from tests.domains.identity.test_identity_row5 import private_key as _private_key
from tests.domains.identity.test_identity_row9 import passkey_app as _passkey_app
from tests.domains.identity.test_identity_row9 import passkeys_on as _passkeys_on

fake_ses = _fake_ses
identity_app = _identity_app
identity_env = _identity_env
identity_tables = _identity_tables
private_key = _private_key
passkey_app = _passkey_app
passkeys_on = _passkeys_on

PASSWORD = "a-long-enough-password-1"


def _sign_up(app: FastAPI) -> tuple[TestClient, UUID]:
    """Register and verify an account, and sign it in.

    Args:
        app: The identity application.

    Returns:
        A client carrying the account's bearer token, and the account's id.
    """
    client = TestClient(app, base_url="https://api.staging.carmodpicker.com")
    email = f"driver-{uuid4().hex[:8]}@example.com"
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    user = UserRepository().get_by_email(email)
    assert user is not None
    UserRepository().update(user.id, email_verified=True)
    signed_in = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert signed_in.status_code == 200, signed_in.text
    client.headers["Authorization"] = f"Bearer {signed_in.json()['access_token']}"
    return client, user.id


def _assert_refused_as_disabled(response: Any) -> None:
    """Assert a response is the 401 a disabled account gets from password login."""
    assert response.status_code == 401, response.text
    assert response.json()["error_code"] == "ACCOUNT_DISABLED"
    assert REFUSAL_MESSAGE in response.text


@pytest.mark.parametrize(
    ("flags", "error_code"),
    [
        ({"disabled": True}, "ACCOUNT_DISABLED"),
        ({"is_service_account": True}, "SERVICE_ACCOUNT"),
        ({"email_verified": False}, "EMAIL_NOT_VERIFIED"),
    ],
    ids=["disabled", "service-account", "unverified"],
)
def test_an_oauth_sign_in_raises_login_rejected_for_a_barred_account(
    dynamo_tables: Any, private_key: Any, flags: dict[str, bool], error_code: str
) -> None:
    """Each of this product's three flags reaches the OAuth callback as `LoginRejected`."""
    settings = IdentitySettings(
        environment="test",
        issuer=ISSUER,
        audience=AUDIENCE,
        signing_key_arns=[KEY_ARN],
        email_verification_required=False,
    )
    hooks = CarModPickerIdentityHooks()
    flows = IdentityFlows(
        settings,
        hooks,
        IdentityStores(credentials=InMemoryCredentialStore(), refresh_tokens=InMemoryRefreshTokenStore()),
        TokenService(settings, FakeKms(private_key)),
    )
    created = hooks.create_user(email="driver@example.com", attributes={"username": "driver"})

    with pytest.raises(LoginRejected) as refused:
        flows.issue_for_oauth({**created, "email_verified": True, **flags}, provider="google")

    assert refused.value.status_code == 401
    assert refused.value.error_code == error_code
    assert refused.value.message == REFUSAL_MESSAGE


def test_a_disabled_account_cannot_begin_totp_enrolment(identity_tables: Any, identity_app: FastAPI) -> None:
    """A token minted before the account was disabled cannot start a second factor."""
    client, user_id = _sign_up(identity_app)
    UserRepository().update(user_id, disabled=True)

    _assert_refused_as_disabled(client.post("/api/auth/totp/enrol"))


def test_a_disabled_account_cannot_activate_totp(identity_tables: Any, identity_app: FastAPI) -> None:
    """An account disabled during enrolment is refused before its code is read."""
    client, user_id = _sign_up(identity_app)
    UserRepository().update(user_id, disabled=True)

    _assert_refused_as_disabled(client.post("/api/auth/totp/activate", json={"code": "000000"}))


@pytest.mark.parametrize(
    ("path", "body"),
    [("/api/auth/totp/enrol", {}), ("/api/auth/totp/activate", {"code": "000000"})],
    ids=["enrol", "activate"],
)
def test_totp_answers_404_for_a_deleted_account(
    identity_tables: Any, identity_app: FastAPI, path: str, body: dict[str, str]
) -> None:
    """A token that outlives its account is told the account is gone."""
    client, user_id = _sign_up(identity_app)
    assert CarModPickerIdentityHooks().delete_user(str(user_id)) is True

    response = client.post(path, json=body)

    assert response.status_code == 404, response.text
    assert response.json()["error_code"] == "USER_NOT_FOUND"


def test_a_disabled_account_cannot_begin_adding_a_passkey(identity_tables: Any, passkey_app: FastAPI) -> None:
    """The passkey routes answer the refusal, where they answered 500 before 0.250.0."""
    client, user_id = _sign_up(passkey_app)
    UserRepository().update(user_id, disabled=True)

    _assert_refused_as_disabled(client.post("/api/auth/passkeys/register/options"))


def test_a_disabled_account_cannot_sign_in_with_a_passkey(
    identity_tables: Any, passkey_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A genuine assertion from a disabled account gets no session."""
    client, user_id = _sign_up(passkey_app)
    UserRepository().update(user_id, disabled=True)

    def finish_login(self: PasskeyService, **ceremony: Any) -> AssertionResult:
        """Stand in for a verified assertion by the disabled account."""
        del self, ceremony
        return AssertionResult(user_id=str(user_id), credential_id="key", user_verified=True, amr=["passkey"])

    monkeypatch.setattr(PasskeyService, "finish_login", finish_login)

    response = client.post(
        "/api/auth/login/passkey/verify", json={"challenge_id": "challenge", "credential": {"id": "key"}}
    )

    _assert_refused_as_disabled(response)
