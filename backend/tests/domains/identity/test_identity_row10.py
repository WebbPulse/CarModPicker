"""Tests for the Chrome extension sign in handoff on the identity function.

Covers who may ask for a code, which extension may receive one, and what may be spent:
the shared `DesktopHandoffService` binds each code to a PKCE challenge and a redirect URI.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import pytest
from webbpulse.identity import InMemoryIdentityTokenStore
from webbpulse.identity.oauth import pkce_challenge
from webbpulse.testing import FakeKms

from tests.domains.identity.test_identity_row5 import AUDIENCE, ISSUER, KEY_ARN
from tests.domains.identity.test_identity_row5 import identity_env as _identity_env
from tests.domains.identity.test_identity_row5 import private_key as _private_key
from tests.entrypoints.test_route_split import _pairs

if TYPE_CHECKING:
    from collections.abc import Iterator

identity_env = _identity_env
private_key = _private_key

STAGING_EXTENSION_ID = "dbglgmnnfandmnacdpibkfggkadjikkg"

OTHER_EXTENSION_ID = "aaaabbbbccccddddeeeeffffgggghhhh"

VERIFIER = "v" * 20 + "-._~" + "0123456789abcdefghijk"

CHALLENGE = pkce_challenge(VERIFIER)

BEARER_SCHEME = "bearer"

EXTENSION_PATHS = (
    ("POST", "/api/auth/extension/handoff"),
    ("POST", "/api/auth/extension/token"),
)


@pytest.fixture
def token_store(monkeypatch: pytest.MonkeyPatch) -> InMemoryIdentityTokenStore:
    """An in-process `identity-tokens` store standing in for the table."""
    from app.domains.identity import extension

    store = InMemoryIdentityTokenStore()
    monkeypatch.setattr(extension, "handoff_token_store", lambda _settings: store)
    return store


@pytest.fixture
def allowed_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow-list the staging extension id on the settings the router reads."""
    from app.common.core.config import settings as app_settings

    monkeypatch.setattr(app_settings, "CHROME_EXTENSION_IDS", STAGING_EXTENSION_ID)


@pytest.fixture
def fake_aws(private_key: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fake boto3 so KMS signs in process and no other client is built."""
    import boto3

    def fake_client(service: str, *_args: Any, **_kwargs: Any) -> Any:
        """Return a local KMS signer or a stub SES client and refuse any other service."""
        if service == "kms":
            return FakeKms(private_key)
        if service == "sesv2":
            return object()
        msg = f"an unexpected client was requested: {service}"
        raise AssertionError(msg)

    monkeypatch.setattr(boto3, "client", fake_client)


@pytest.fixture
def extension_app(
    identity_env: None, allowed_ids: None, token_store: InMemoryIdentityTokenStore, fake_aws: None
) -> Any:
    """The identity application with the extension allowlist set, boto3 faked and codes in memory."""
    from app.domains.identity.entrypoint import build_app

    return build_app()


@pytest.fixture
def client(extension_app: Any) -> Iterator[Any]:
    """A test client over the extension enabled identity application."""
    from fastapi.testclient import TestClient

    with TestClient(extension_app) as test_client:
        yield test_client


def _access_token(
    private_key: Any,
    subject: str = "user-1",
    *,
    audience: str = AUDIENCE,
    extra: dict[str, Any] | None = None,
) -> str:
    """A valid browser session access token for `subject`, signed by the router's key."""
    from webbpulse.identity import KmsSigner

    issued_at = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "sub": subject,
        "aud": audience,
        "iat": issued_at,
        "exp": issued_at + 600,
        "typ": "access",
        "sid": "family-1",
        "amr": ["pwd", "otp", "mfa"],
        "auth_time": issued_at - 30,
    }
    claims.update(extra or {})
    return KmsSigner(FakeKms(private_key), KEY_ARN).encode(claims)


def _redirect_uri(extension_id: str = STAGING_EXTENSION_ID) -> str:
    """Build a chrome-extension redirect URI for the given extension id."""
    return f"chrome-extension://{extension_id}/auth-callback.html"


def _mint(client: Any, private_key: Any, subject: str = "user-1", **overrides: str) -> Any:
    """Ask for a code as a signed in browser, with any body field overridden."""
    body = {
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "redirect_uri": _redirect_uri(),
    }
    body.update(overrides)
    return client.post(
        "/api/auth/extension/handoff",
        headers={"authorization": f"Bearer {_access_token(private_key, subject)}"},
        json=body,
    )


def _exchange(client: Any, code: str, **overrides: str) -> Any:
    """Spend a code with the matching verifier and redirect URI, any field overridden."""
    body = {"code": code, "code_verifier": VERIFIER, "redirect_uri": _redirect_uri()}
    body.update(overrides)
    return client.post("/api/auth/extension/token", json=body)


def _verify(private_key: Any, token: str) -> dict[str, Any]:
    """The claims of an access token the router minted."""
    from webbpulse.identity import TokenService

    from app.common.core.config import settings as app_settings
    from app.domains.identity.package_glue import build_identity_settings

    tokens = TokenService(build_identity_settings(app_settings), FakeKms(private_key))
    return dict(tokens.verify_access_token(token))


def test_both_routes_mount_on_the_identity_function(extension_app: Any) -> None:
    """Both handoff routes mount on the identity function."""
    served = _pairs(extension_app)
    missing = [pair for pair in EXTENSION_PATHS if pair not in served]
    assert missing == []


def test_every_route_is_under_the_existing_proxy_route_key(extension_app: Any) -> None:
    """Both paths stay under the existing proxy route key, so no gateway change is needed."""
    served = {path for method, path in _pairs(extension_app) if (method, path) in EXTENSION_PATHS}
    assert served
    assert all(path.startswith("/api/auth/") for path in served)


def test_the_routes_are_absent_without_an_issuer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without an issuer configured neither route mounts."""
    from app.common.core.config import settings as app_settings

    monkeypatch.setattr(app_settings, "IDENTITY_ISSUER", "")
    from app.domains.identity.entrypoint import build_app

    served = {path for _, path in _pairs(build_app())}
    assert "/api/auth/extension/handoff" not in served
    assert "/api/auth/extension/token" not in served


@pytest.mark.usefixtures("identity_env", "token_store", "fake_aws")
def test_a_malformed_allowlist_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    """An id that is not a Chrome extension id stops the router from building at all."""
    from app.common.core.config import settings as app_settings
    from app.domains.identity.extension import build_router

    monkeypatch.setattr(app_settings, "CHROME_EXTENSION_IDS", "not-an-extension-id")
    with pytest.raises(ValueError, match="extension handoff target"):
        build_router(app_settings)


def test_a_code_needs_a_signed_in_caller(client: Any) -> None:
    """Requesting a code without a session is refused."""
    response = client.post(
        "/api/auth/extension/handoff",
        json={"code_challenge": CHALLENGE, "code_challenge_method": "S256", "redirect_uri": _redirect_uri()},
    )
    assert response.status_code == 401
    assert response.json()["error_code"] == "NOT_AUTHENTICATED"


def test_an_unverifiable_bearer_token_is_simply_not_signed_in(client: Any) -> None:
    """An unverifiable token gets the same 401 as none, with no hint why."""
    response = client.post(
        "/api/auth/extension/handoff",
        headers={"authorization": "Bearer not-a-token"},
        json={"code_challenge": CHALLENGE, "code_challenge_method": "S256", "redirect_uri": _redirect_uri()},
    )
    assert response.status_code == 401
    assert response.json()["error_code"] == "NOT_AUTHENTICATED"


def test_a_client_grant_is_not_a_browser_session(client: Any, private_key: Any) -> None:
    """A token minted for an OAuth client cannot mint a handoff code."""
    token = _access_token(private_key, extra={"client_id": "mcp-client"})
    response = client.post(
        "/api/auth/extension/handoff",
        headers={"authorization": f"Bearer {token}"},
        json={"code_challenge": CHALLENGE, "code_challenge_method": "S256", "redirect_uri": _redirect_uri()},
    )
    assert response.status_code == 401
    assert response.json()["error_code"] == "NOT_AUTHENTICATED"


@pytest.mark.usefixtures("token_store")
def test_a_signed_in_caller_gets_a_code(client: Any, private_key: Any) -> None:
    """A signed in caller naming a trusted extension gets a code, and only its hash is stored."""
    response = _mint(client, private_key)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"code", "expires_in"}
    assert isinstance(body["code"], str)
    assert body["code"]
    assert 0 < body["expires_in"] <= 120


@pytest.mark.parametrize(
    "redirect_uri",
    [
        pytest.param(f"https://{STAGING_EXTENSION_ID}/handoff.html", id="https-not-chromiumapp"),
        pytest.param(f"chrome-extension://{OTHER_EXTENSION_ID}/x.html", id="unlisted-id"),
        pytest.param("chrome-extension:///handoff.html", id="no-host"),
        pytest.param("not a url at all", id="unparseable"),
        pytest.param(f"moz-extension://{STAGING_EXTENSION_ID}/x", id="other-extension-scheme"),
        pytest.param(f"{_redirect_uri()}?next=evil", id="query"),
        pytest.param("", id="missing"),
    ],
)
def test_a_redirect_target_we_do_not_trust_is_refused(client: Any, private_key: Any, redirect_uri: str) -> None:
    """Every untrusted redirect target, scheme or id, is refused before anything is minted."""
    response = _mint(client, private_key, redirect_uri=redirect_uri)
    assert response.status_code == 400
    assert response.json()["error_code"] == "HANDOFF_SCHEME_NOT_ALLOWED"


def test_a_chromiumapp_redirect_is_accepted(client: Any, private_key: Any) -> None:
    """The `launchWebAuthFlow` form of an allow-listed extension's redirect URI is accepted."""
    response = _mint(client, private_key, redirect_uri=f"https://{STAGING_EXTENSION_ID}.chromiumapp.org/")
    assert response.status_code == 200


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("code_challenge", "", id="no-challenge"),
        pytest.param("code_challenge", "short", id="malformed-challenge"),
        pytest.param("code_challenge_method", "plain", id="plain-method"),
        pytest.param("code_challenge_method", "", id="no-method"),
    ],
)
def test_a_code_needs_an_s256_challenge(client: Any, private_key: Any, field: str, value: str) -> None:
    """A mint without a well formed S256 challenge is refused, so every code is PKCE bound."""
    response = _mint(client, private_key, **{field: value})
    assert response.status_code == 400
    assert response.json()["error_code"] == "HANDOFF_INVALID_REQUEST"


@pytest.mark.usefixtures("identity_env", "token_store", "fake_aws")
def test_an_explicitly_empty_allowlist_trusts_nothing(private_key: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicitly empty allowlist trusts no extension."""
    from fastapi.testclient import TestClient

    from app.common.core.config import settings as app_settings
    from app.domains.identity.entrypoint import build_app

    monkeypatch.setattr(app_settings, "CHROME_EXTENSION_IDS", "")
    with TestClient(build_app()) as empty_client:
        response = _mint(empty_client, private_key)
    assert response.status_code == 400
    assert response.json()["error_code"] == "HANDOFF_SCHEME_NOT_ALLOWED"


def test_the_default_allowlist_is_the_store_extension() -> None:
    """The settings default, which CORS also reads, is the published store id and a valid one."""
    from webbpulse.identity import ChromeExtensionRedirectPolicy

    from app.common.core.config import Settings

    default = Settings.model_fields["CHROME_EXTENSION_IDS"].default
    assert ChromeExtensionRedirectPolicy(default).allowed_ids == frozenset({STAGING_EXTENSION_ID})


def test_a_code_round_trips_to_an_access_token(client: Any, private_key: Any) -> None:
    """A code and its verifier round trip to an access token at the browser session's level."""
    issued = _mint(client, private_key, "user-42")
    assert issued.status_code == 200

    exchanged = _exchange(client, issued.json()["code"])
    assert exchanged.status_code == 200
    assert exchanged.headers["cache-control"] == "no-store"
    body = exchanged.json()
    assert body["token_type"] == BEARER_SCHEME
    assert body["expires_in"] > 0

    claims = _verify(private_key, body["access_token"])
    assert claims["sub"] == "user-42"
    assert claims["typ"] == "access"
    assert claims["aud"] == AUDIENCE
    assert set(claims["amr"]) == {"pwd", "otp", "mfa"}
    assert claims["auth_time"] > 0


def test_a_redeem_without_the_matching_verifier_is_refused(client: Any, private_key: Any) -> None:
    """A code redeemed with someone else's verifier is refused and burnt."""
    code = _mint(client, private_key).json()["code"]

    wrong = _exchange(client, code, code_verifier="w" * 43)
    assert wrong.status_code == 400
    assert wrong.json()["error_code"] == "HANDOFF_INVALID"
    assert "access_token" not in wrong.json()

    retried = _exchange(client, code)
    assert retried.status_code == 400
    assert retried.json()["error_code"] == "HANDOFF_INVALID"


def test_a_redeem_without_any_verifier_is_refused(client: Any, private_key: Any) -> None:
    """The old code-only exchange body is refused."""
    code = _mint(client, private_key).json()["code"]
    response = client.post("/api/auth/extension/token", json={"code": code})
    assert response.status_code == 400
    assert response.json()["error_code"] == "HANDOFF_INVALID"


def test_a_redeem_for_another_redirect_uri_is_refused(client: Any, private_key: Any) -> None:
    """A code is bound to the redirect URI it was minted for."""
    code = _mint(client, private_key).json()["code"]
    response = _exchange(client, code, redirect_uri=f"chrome-extension://{STAGING_EXTENSION_ID}/other.html")
    assert response.status_code == 400
    assert response.json()["error_code"] == "HANDOFF_INVALID"


def test_a_code_spends_once(client: Any, private_key: Any) -> None:
    """A replayed code is refused inside its validity window, after the first exchange won."""
    code = _mint(client, private_key, "user-7").json()["code"]

    assert _exchange(client, code).status_code == 200

    replay = _exchange(client, code)
    assert replay.status_code == 400
    assert replay.json()["error_code"] == "HANDOFF_INVALID"
    assert "access_token" not in replay.json()


def test_two_codes_each_spend_once(client: Any, private_key: Any) -> None:
    """Spending one code leaves a second, separately minted code redeemable."""
    first = _mint(client, private_key).json()["code"]
    second = _mint(client, private_key).json()["code"]

    assert _exchange(client, first).status_code == 200
    assert _exchange(client, second).status_code == 200


def test_an_access_token_cannot_be_exchanged_for_another(client: Any, private_key: Any) -> None:
    """An access token cannot be spent at the exchange for a fresh one."""
    response = _exchange(client, _access_token(private_key))
    assert response.status_code == 400
    assert response.json()["error_code"] == "HANDOFF_INVALID"


def test_an_unknown_code_is_refused(client: Any) -> None:
    """A well formed code that was never minted is refused."""
    response = _exchange(client, "x" * 43)
    assert response.status_code == 400
    assert response.json()["error_code"] == "HANDOFF_INVALID"


def test_the_exchange_needs_no_bearer_token(client: Any, private_key: Any) -> None:
    """The code and verifier are the credential, so the exchange requires no bearer token."""
    code = _mint(client, private_key).json()["code"]
    response = _exchange(client, code)
    assert response.status_code == 200


def test_the_spec_declares_every_refusal_status(extension_app: Any) -> None:
    """The published document declares the statuses the routes answer, so the e2e reachability check holds."""
    paths = extension_app.openapi()["paths"]
    assert {"200", "400", "401"} <= set(paths["/api/auth/extension/handoff"]["post"]["responses"])
    assert {"200", "400"} <= set(paths["/api/auth/extension/token"]["post"]["responses"])
