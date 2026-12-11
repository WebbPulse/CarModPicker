"""The Chrome extension's sign in handoff: two thin routes under `/api/auth` over the shared service.

The web page trades a signed in session for a single use code bound to the extension's
PKCE challenge and redirect URI, and the extension redeems that code with its verifier for
an access token. `webbpulse.identity.DesktopHandoffService` under a
`ChromeExtensionRedirectPolicy` does the minting, the allowlist, the one-shot spend and the
verifier check; these routes only read the caller and shape the responses.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from fastapi import Request
from pydantic import BaseModel, Field

if TYPE_CHECKING:  # pragma: no cover
    from fastapi import APIRouter
    from webbpulse.identity import DesktopHandoffService, HandoffRejected, IdentityTokenStore, TokenService

    from app.common.core.config import Settings

_log = logging.getLogger(__name__)

HANDOFF_PATH = "/extension/handoff"

HANDOFF_EXCHANGE_PATH = "/extension/token"

HANDOFF_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"description": "The redirect URI is not an allow-listed extension's, or the challenge is not S256"},
    401: {"description": "No browser session bearer token was presented"},
}

HANDOFF_EXCHANGE_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"description": "The code is unknown, spent, expired, or does not match the verifier or redirect URI"},
}


def handoff_token_store(settings: "Settings") -> "IdentityTokenStore":
    """The `identity-tokens` store handoff codes are written to and spent from.

    Args:
        settings: The application settings naming the table prefix and endpoint.

    Returns:
        The package's identity token store over this deployment's table.

    Raises:
        RuntimeError: The package built no identity token store.
    """
    from app.domains.identity.package_glue import build_identity_stores

    store = build_identity_stores(settings).identity_tokens
    if store is None:
        msg = "The identity stores carry no identity-tokens store for the extension handoff."
        raise RuntimeError(msg)
    return store


def build_handoff_service(settings: "Settings") -> "DesktopHandoffService":
    """The shared handoff service, bound to the extension ids in `CHROME_EXTENSION_IDS`.

    Args:
        settings: The application settings.

    Returns:
        A service that binds codes to an allow-listed extension's redirect URI.

    Raises:
        ValueError: An entry of `CHROME_EXTENSION_IDS` is not a Chrome extension id.
    """
    from webbpulse.identity import ChromeExtensionRedirectPolicy, DesktopHandoffService

    from app.domains.identity.package_glue import build_identity_settings

    return DesktopHandoffService(
        build_identity_settings(settings),
        handoff_token_store(settings),
        redirect_policy=ChromeExtensionRedirectPolicy(settings.CHROME_EXTENSION_IDS),
    )


class HandoffRequest(BaseModel):
    """What the handoff page posts: the extension's PKCE challenge and redirect URI.

    Defined at module scope because `from __future__ import annotations` makes
    FastAPI resolve the body annotation against module globals, not local scope.
    """

    code_challenge: str = Field(default="", max_length=128)
    code_challenge_method: str = Field(default="", max_length=16)
    redirect_uri: str = Field(default="", max_length=2048)


class TokenRequest(BaseModel):
    """What the extension posts to spend a code. See `HandoffRequest` on scope."""

    code: str = Field(default="", max_length=4096)
    code_verifier: str = Field(default="", max_length=4096)
    redirect_uri: str = Field(default="", max_length=2048)


def _amr_of(claims: dict[str, Any]) -> tuple[str, ...]:
    """The `amr` of verified claims, whether it arrived as a list or the gateway's string.

    Args:
        claims: The caller's verified claims.

    Returns:
        The authentication methods, or an empty tuple when none were carried.
    """
    from webbpulse.identity.claims import coerce_claims

    value = coerce_claims(claims).get("amr")
    if isinstance(value, list):
        return tuple(str(method) for method in value if str(method) != "mfa")
    return ()


def _int_of(value: object) -> int:
    """An integer claim, or 0 when absent or malformed.

    Args:
        value: The raw claim.

    Returns:
        The claim as an integer.
    """
    try:
        return int(float(str(value)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _caller_claims(request: Request, tokens: "TokenService") -> dict[str, Any]:
    """The verified claims of a browser session making the request, or `{}` for nobody.

    Prefers the gateway authorizer's already-checked claims, falling back to verifying
    the bearer locally. A token minted for a client grant or another audience is not a
    browser session, so it is nobody here too. Never raises.

    Args:
        request: The incoming request.
        tokens: The service that verifies a bearer token.

    Returns:
        The claims, or an empty mapping.
    """
    from webbpulse.identity.claims import ClaimsUnavailable, is_browser_session, read_authorizer_claims

    claims: dict[str, Any] | None
    try:
        claims = dict(read_authorizer_claims(request).raw)
    except ClaimsUnavailable:
        claims = None
    if claims is None:
        scheme, _, presented = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not presented:
            return {}
        try:
            claims = dict(tokens.verify_access_token(presented))
        except Exception:
            return {}
    if not str(claims.get("sub", "")) or not is_browser_session(claims, tokens.settings.audience):
        return {}
    return claims


def build_router(settings: "Settings") -> "APIRouter":
    """The two extension routes, mounted by the caller with no prefix of its own.

    Paths come from `identity_prefix(settings)`, the one source of truth for where
    these live. The handoff service is built once per router, and the KMS client
    behind the token service on the first signature.

    Args:
        settings: The application settings.

    Returns:
        A router with the mint and exchange routes.

    Raises:
        ValueError: `CHROME_EXTENSION_IDS` names something that is not an extension id.
    """
    from fastapi import APIRouter
    from fastapi.responses import JSONResponse
    from webbpulse.http import error_body
    from webbpulse.identity import HandoffRejected, TokenService, identity_prefix
    from webbpulse.identity.mfa import access_token_amr

    from app.domains.identity.lazy_clients import lazy_signing_client
    from app.domains.identity.package_glue import build_identity_settings

    identity_settings = build_identity_settings(settings)
    tokens = TokenService(identity_settings, lazy_signing_client(identity_settings))
    handoff = build_handoff_service(settings)
    prefix = identity_prefix(identity_settings)

    router = APIRouter()

    def refused(request: Request, rejection: "HandoffRejected") -> JSONResponse:
        """Render a refusal in the shared error envelope the auth client classifies.

        Args:
            request: The incoming request.
            rejection: The service's refusal.

        Returns:
            The error response, never cached.
        """
        return JSONResponse(
            error_body(rejection.status_code, rejection.message, request, error_code=rejection.error_code),
            status_code=rejection.status_code,
            headers={"Cache-Control": "no-store"},
        )

    @router.post(f"{prefix}{HANDOFF_PATH}", responses=HANDOFF_RESPONSES, response_model=None)
    async def issue_handoff_code(body: HandoffRequest, request: Request) -> JSONResponse:
        """Mint a single use code for a signed in browser and an allow-listed extension.

        Answers `{"code", "expires_in"}`. The code carries the browser session's `amr`
        and `auth_time`, so the extension signs in at no higher level than the browser.
        """
        claims = _caller_claims(request, tokens)
        try:
            minted = handoff.mint(
                str(claims.get("sub", "")),
                code_challenge=body.code_challenge,
                code_challenge_method=body.code_challenge_method,
                redirect_uri=body.redirect_uri,
                amr=_amr_of(claims) or ("pwd",),
                auth_time=_int_of(claims.get("auth_time", 0)),
                family_id=str(claims.get("sid", "")),
            )
        except HandoffRejected as rejection:
            _log.info("extension handoff mint refused: %s", rejection.error_code)
            return refused(request, rejection)
        _log.info("extension.handoff issued for %s", claims.get("sub"))
        return JSONResponse(
            {"code": minted.code, "expires_in": minted.expires_in},
            headers={"Cache-Control": "no-store"},
        )

    @router.post(f"{prefix}{HANDOFF_EXCHANGE_PATH}", responses=HANDOFF_EXCHANGE_RESPONSES, response_model=None)
    async def exchange_handoff_code(body: TokenRequest, request: Request) -> JSONResponse:
        """Exchange a code and its PKCE verifier for an access token, unauthenticated by design.

        The code is spent before the verifier and redirect URI are checked, so a wrong
        guess burns it. Every failure is the same `HANDOFF_INVALID` refusal.
        """
        try:
            redeemed = handoff.redeem(body.code, code_verifier=body.code_verifier, redirect_uri=body.redirect_uri)
        except HandoffRejected as rejection:
            _log.info("extension handoff exchange refused: %s", rejection.error_code)
            return refused(request, rejection)

        access_token = tokens.mint_access_token(
            redeemed.user_id,
            claims={
                "amr": list(access_token_amr(redeemed.amr or ("pwd",))),
                "auth_time": redeemed.auth_time,
            },
        )
        _log.info("extension.token issued for %s", redeemed.user_id)
        return JSONResponse(
            {
                "access_token": access_token,
                "token_type": "bearer",
                "expires_in": int(identity_settings.access_token_ttl.total_seconds()),
            },
            headers={"Cache-Control": "no-store"},
        )

    return router
