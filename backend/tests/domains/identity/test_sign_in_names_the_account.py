"""Every way into the product issues an access token whose subject is the account's own id.

The frontend refuses a token it cannot tie to an account, so a method that left the subject
out would lock its users out. The extension handoff has the same case in
`test_identity_row10.py`, `test_a_code_round_trips_to_an_access_token`.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.identity import IdentitySettings, TokenService, totp
from webbpulse.identity.oauth import OAuthIdentity, OAuthService
from webbpulse.identity.passkeys import AssertionResult, PasskeyService
from webbpulse.testing import FakeKms

from app.common.db.dynamo.users import UserRepository
from tests.domains.identity.test_identity_row5 import AUDIENCE, ISSUER, KEY_ARN
from tests.domains.identity.test_identity_row5 import fake_ses as _fake_ses
from tests.domains.identity.test_identity_row5 import identity_app as _identity_app
from tests.domains.identity.test_identity_row5 import identity_env as _identity_env
from tests.domains.identity.test_identity_row5 import identity_tables as _identity_tables
from tests.domains.identity.test_identity_row5 import private_key as _private_key
from tests.domains.identity.test_identity_row9 import FRONTEND_ORIGIN
from tests.domains.identity.test_identity_row9 import oauth_app as _oauth_app
from tests.domains.identity.test_identity_row9 import oauth_on as _oauth_on
from tests.domains.identity.test_identity_row9 import passkey_app as _passkey_app
from tests.domains.identity.test_identity_row9 import passkeys_on as _passkeys_on

fake_ses = _fake_ses
identity_app = _identity_app
identity_env = _identity_env
identity_tables = _identity_tables
private_key = _private_key
oauth_app = _oauth_app
oauth_on = _oauth_on
passkey_app = _passkey_app
passkeys_on = _passkeys_on

PASSWORD = "a-long-enough-password-1"


def _client(app: FastAPI) -> TestClient:
    """A browser-like client on the host the session cookie is scoped to.

    Args:
        app: The identity application.

    Returns:
        A client that sends the frontend's origin and follows no redirect.
    """
    return TestClient(
        app,
        base_url="https://api.staging.carmodpicker.com",
        headers={"Origin": FRONTEND_ORIGIN},
        follow_redirects=False,
    )


def _verified_account(client: TestClient) -> tuple[str, UUID]:
    """Register an account through the sign-up route and mark its address verified.

    Args:
        client: A client on the identity application.

    Returns:
        The account's email address and id.
    """
    email = f"driver-{uuid4().hex[:8]}@example.com"
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    user = UserRepository().get_by_email(email)
    assert user is not None
    UserRepository().update(user.id, email_verified=True)
    return email, user.id


def _log_in(client: TestClient, email: str) -> dict[str, Any]:
    """Send the password form and return its accepted answer.

    Args:
        client: A client on the identity application.
        email: The account's address.

    Returns:
        The response body: a token, or the second factor's ticket.
    """
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return dict(response.json())


def _subject(private_key: Any, token: str) -> str:
    """The subject of an access token the application signed.

    Args:
        private_key: The key the application signs with.
        token: The access token.

    Returns:
        The verified `sub` claim.
    """
    settings = IdentitySettings(environment="test", issuer=ISSUER, audience=AUDIENCE, signing_key_arns=[KEY_ARN])
    return str(TokenService(settings, FakeKms(private_key)).verify_access_token(token)["sub"])


def test_sign_up_issues_no_token_until_the_address_is_verified(identity_tables: Any, identity_app: FastAPI) -> None:
    """Sign-up answers without a token, so its first session is a password sign-in."""
    response = _client(identity_app).post(
        "/api/auth/register", json={"email": f"new-{uuid4().hex[:8]}@example.com", "password": PASSWORD}
    )

    assert response.status_code == 403, response.text
    assert response.json()["error_code"] == "EMAIL_VERIFICATION_REQUIRED"
    assert "access_token" not in response.json()
    assert "set-cookie" not in response.headers


def test_a_password_sign_in_and_its_refresh_name_the_account(
    identity_tables: Any, identity_app: FastAPI, private_key: Any
) -> None:
    """The first token and the refreshed one carry the same account id."""
    client = _client(identity_app)
    email, user_id = _verified_account(client)

    signed_in = _log_in(client, email)
    refreshed = client.post("/api/auth/refresh")

    assert refreshed.status_code == 200, refreshed.text
    assert _subject(private_key, signed_in["access_token"]) == str(user_id)
    assert _subject(private_key, refreshed.json()["access_token"]) == str(user_id)


@pytest.mark.parametrize("factor", ["totp", "recovery-code"])
def test_a_second_factor_sign_in_names_the_account(
    identity_tables: Any, identity_app: FastAPI, private_key: Any, factor: str
) -> None:
    """An authenticator code and a recovery code both finish as the account that began."""
    client = _client(identity_app)
    email, user_id = _verified_account(client)
    bearer = {"Authorization": f"Bearer {_log_in(client, email)['access_token']}"}
    enrolment = client.post("/api/auth/totp/enrol", headers=bearer)
    assert enrolment.status_code == 200, enrolment.text
    seed = parse_qs(urlsplit(enrolment.json()["provisioning_uri"]).query)["secret"][0]
    step = totp.current_step()
    activated = client.post(
        "/api/auth/totp/activate", json={"code": totp.generate_code(seed, step=step)}, headers=bearer
    )
    assert activated.status_code == 200, activated.text

    challenge = _log_in(client, email)
    assert "access_token" not in challenge
    code = (
        totp.generate_code(seed, step=step + 1) if factor == "totp" else str(activated.json()["recovery_codes"][0])
    )
    completed = client.post("/api/auth/login/totp", json={"mfa_ticket": challenge["mfa_ticket"], "code": code})

    assert completed.status_code == 200, completed.text
    assert _subject(private_key, completed.json()["access_token"]) == str(user_id)


def test_a_passkey_sign_in_names_the_account(
    identity_tables: Any, passkey_app: FastAPI, private_key: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A verified assertion signs in as the account the passkey belongs to."""
    client = _client(passkey_app)
    _, user_id = _verified_account(client)

    def finish_login(self: PasskeyService, **ceremony: Any) -> AssertionResult:
        """Stand in for the authenticator, which a unit test has none of."""
        del self, ceremony
        return AssertionResult(user_id=str(user_id), credential_id="key", user_verified=True, amr=["passkey"])

    monkeypatch.setattr(PasskeyService, "finish_login", finish_login)

    response = client.post(
        "/api/auth/login/passkey/verify", json={"challenge_id": "challenge", "credential": {"id": "key"}}
    )

    assert response.status_code == 200, response.text
    assert _subject(private_key, response.json()["access_token"]) == str(user_id)


@pytest.mark.parametrize("provider", ["google", "github"])
def test_a_provider_sign_in_names_the_account(
    identity_tables: Any, oauth_app: FastAPI, private_key: Any, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    """The session a provider callback sets refreshes to a token for the account it created.

    Only the provider's own answer is stood in for. The start, the state, the callback and
    the refresh the page makes on return are the served routes.
    """
    email = f"{provider}-{uuid4().hex[:8]}@example.com"

    def identity_from_callback(self: OAuthService, name: str, **exchange: Any) -> OAuthIdentity:
        """Stand in for the provider's answer to the code exchange."""
        del self, exchange
        return OAuthIdentity(provider=name, subject=uuid4().hex, email=email, email_verified=True, name="Driver")

    monkeypatch.setattr(OAuthService, "identity_from_callback", identity_from_callback)
    client = _client(oauth_app)

    started = client.get(f"/api/auth/oauth/{provider}/start")
    assert started.status_code == 302, started.text
    state = parse_qs(urlsplit(started.headers["location"]).query)["state"][0]
    returned = client.get("/api/auth/oauth/callback", params={"state": state, "code": "code"})
    assert returned.status_code == 303, returned.text
    assert "oauth_error" not in returned.headers["location"], returned.headers["location"]
    refreshed = client.post("/api/auth/refresh")

    assert refreshed.status_code == 200, refreshed.text
    user = UserRepository().get_by_email(email)
    assert user is not None
    assert _subject(private_key, refreshed.json()["access_token"]) == str(user.id)
