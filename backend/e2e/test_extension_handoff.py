"""The Chrome extension sign in handoff against the deployed stage.

The handoff binds every code to a PKCE S256 challenge and a redirect URI, and the token
route redeems it only with the matching verifier. The unit suite drives these routes in
process; these cases prove the deployed gateway, identity function and `identity-tokens`
table agree: a matching verifier redeems to a working access token, and a wrong one is
refused with no token and burns the code.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Any

from app.common.core.config import Settings

HANDOFF_PATH = "/api/auth/extension/handoff"

TOKEN_PATH = "/api/auth/extension/token"  # noqa: S105

HANDOFF_INVALID = "HANDOFF_INVALID"


def _extension_id() -> str:
    """The first allow-listed extension id, which the deployed stages run with unchanged."""
    default = str(Settings.model_fields["CHROME_EXTENSION_IDS"].default)
    return next(value.strip() for value in default.split(",") if value.strip())


def _redirect_uri() -> str:
    """The extension callback a code is minted for and redeemed against."""
    return f"chrome-extension://{_extension_id()}/auth-callback.html"


def _verifier() -> str:
    """A fresh RFC 7636 code verifier, 43 URL-safe characters."""
    return secrets.token_urlsafe(32)


def _challenge(verifier: str) -> str:
    """The S256 challenge of a verifier, unpadded base64url of its SHA-256 digest."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _mint(api: Any, verifier: str) -> str:
    """Mint a handoff code as the signed in e2e user, bound to the verifier's challenge.

    Args:
        api: The authenticated e2e client.
        verifier: The verifier whose challenge the code is bound to.

    Returns:
        The one time code.
    """
    response = api.post(
        HANDOFF_PATH,
        json={
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
            "redirect_uri": _redirect_uri(),
        },
    )
    assert response.status_code == 200, response.text[:400]
    code = response.json().get("code")
    assert isinstance(code, str), response.text[:400]
    assert code
    return code


def _redeem(anon: Any, code: str, verifier: str) -> Any:
    """Redeem a code anonymously, as the extension does, with the given verifier.

    Args:
        anon: The anonymous e2e client.
        code: The handoff code.
        verifier: The verifier presented with it.

    Returns:
        The token route's response.
    """
    return anon.post(
        TOKEN_PATH,
        json={"code": code, "code_verifier": verifier, "redirect_uri": _redirect_uri()},
    )


class TestExtensionHandoff:
    """The PKCE bound extension handoff, minted by the browser session and redeemed by the extension."""

    def test_matching_verifier_redeems_to_a_working_token(self, api: Any, anon: Any, e2e_user_id: str) -> None:
        """A code redeemed with its own verifier answers a bearer token that signs in as the e2e user."""
        verifier = _verifier()
        response = _redeem(anon, _mint(api, verifier), verifier)
        assert response.status_code == 200, response.text[:400]
        assert response.headers.get("cache-control") == "no-store"
        body = response.json()
        assert body.get("token_type") == "bearer"
        token = body.get("access_token")
        assert isinstance(token, str), response.text[:400]
        assert token

        me = anon.get("/api/users/me", headers={"authorization": f"Bearer {token}"})
        assert me.status_code == 200, me.text[:400]
        assert str(me.json()["id"]) == e2e_user_id

    def test_wrong_verifier_is_refused_and_burns_the_code(self, api: Any, anon: Any) -> None:
        """A wrong verifier answers 400 HANDOFF_INVALID with no token, and the code no longer redeems."""
        verifier = _verifier()
        code = _mint(api, verifier)

        wrong = _redeem(anon, code, _verifier())
        assert wrong.status_code == 400, wrong.text[:400]
        assert wrong.json().get("error_code") == HANDOFF_INVALID, wrong.text[:400]
        assert "access_token" not in wrong.json()

        retried = _redeem(anon, code, verifier)
        assert retried.status_code == 400, retried.text[:400]
        assert retried.json().get("error_code") == HANDOFF_INVALID, retried.text[:400]
        assert "access_token" not in retried.json()
