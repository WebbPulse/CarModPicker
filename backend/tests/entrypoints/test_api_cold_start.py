"""What the `api` function may import before it answers its first request.

The function runs every domain in one process, and its cold start compiles every
module it imports, so a library only one route needs is imported by that route.
"""

from __future__ import annotations

import json
import subprocess  # nosec B404
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]

DEFERRED_LIBRARIES = ("stripe", "bs4", "PIL", "httpx")
"""Imported on first use by billing, page parsing, image processing and remote image fetches."""

PROBE = """
import json, sys
from app.common.composition.api import build_app

app = build_app()
print(json.dumps({"routes": len(app.routes), "modules": sorted(sys.modules)}))
"""


def _probe() -> dict[str, object]:
    """Build the `api` application in a fresh interpreter and report what it imported.

    Returns:
        The route count and every module name loaded once the application is built.
    """
    result = subprocess.run(  # nosec B603
        [sys.executable, "-c", PROBE],
        cwd=str(BACKEND),
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(BACKEND), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, f"the api application failed to build:\n{result.stderr}"
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def loaded_modules() -> list[str]:
    """The modules the built `api` application holds, from one subprocess per test module.

    Returns:
        Every module name loaded once the application is built.
    """
    probe = _probe()
    routes = probe["routes"]
    assert isinstance(routes, int)
    assert routes > 0
    modules = probe["modules"]
    assert isinstance(modules, list)
    return [str(name) for name in modules]


@pytest.mark.parametrize("library", DEFERRED_LIBRARIES)
def test_building_the_api_does_not_import_a_deferred_library(library: str, loaded_modules: list[str]) -> None:
    """No library a single route needs is imported while the application is built."""
    leaked = [name for name in loaded_modules if name == library or name.startswith(f"{library}.")]
    assert leaked == [], f"{library} is imported at cold start by: {leaked[:5]}"


def test_a_stripe_failure_still_answers_502_after_the_deferred_import() -> None:
    """The billing routes resolve `stripe.StripeError` when the handler runs, not at import."""
    import stripe
    from fastapi import HTTPException

    from app.domains.users.endpoints import billing

    with pytest.raises(HTTPException) as raised:
        billing._raise_stripe_error(stripe.StripeError("refused"))  # pyright: ignore[reportPrivateUsage]
    assert raised.value.status_code == 502


def test_page_parsing_still_reads_html_after_the_deferred_import() -> None:
    """Description cleanup, page parsing and sanitizing import bs4 when they run."""
    from app.common.api.services.page_parser import normalize_description_text, parse_page
    from app.domains.admin.services.page_html_sanitizer import sanitize_html

    assert normalize_description_text("<p>Cold <b>air</b> intake</p>") == "Cold air intake"
    page = parse_page(
        '<html><head><meta property="og:title" content="Intake"></head><body>$199.99</body></html>',
        "https://example.com/intake",
    )
    assert page is not None
    assert page.name == "Intake"
    assert page.price_cents == 19999
    assert "secret" not in sanitize_html('<form><input value="secret"></form>')


DEPLOYED_ENV: Mapping[str, str] = {
    "APP_ENVIRONMENT": "staging",
    "DEBUG": "false",
    "DYNAMODB_TABLE_PREFIX": "carmodpicker-staging",
    "RUN_STARTUP_TASKS": "false",
    "APP_SECRETS_ARN": "arn:aws:secretsmanager:us-west-2:123456789012:secret:carmodpicker-staging/app-AbCdEf",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "https://xray.us-west-2.amazonaws.com/v1/traces",
    "EMAIL_FROM": "no-reply@staging.example.test",
    "EMAIL_ENABLED": "true",
    "IDENTITY_ENVIRONMENT": "staging",
    "IDENTITY_ISSUER": "https://api.staging.example.test/api/auth",
    "IDENTITY_AUDIENCE": "carmodpicker-staging-api",
    "IDENTITY_JWKS_URL": "https://api.staging.example.test/api/auth/.well-known/jwks.json",
    "IDENTITY_SIGNING_KEY_ARNS": '["arn:aws:kms:us-west-2:123456789012:key/00000000-0000-0000-0000-000000000000"]',
    "IDENTITY_PRODUCT_NAME": "CarModPicker",
    "IDENTITY_RP_NAME": "CarModPicker",
    "IDENTITY_RP_ID": "staging.example.test",
    "IDENTITY_SUPPORT_EMAIL": "support@staging.example.test",
    "IDENTITY_FRONTEND_BASE_URL": "https://www.staging.example.test",
    "IDENTITY_EMAIL_FROM": "no-reply@staging.example.test",
    "IDENTITY_SES_CONFIGURATION_SET": "carmodpicker-transactional",
    "IDENTITY_REGISTRATION_ENABLED": "true",
    "IDENTITY_REGISTRATION_ATTRIBUTES": '["username"]',
    "IDENTITY_TOTP_CIPHER": "secret",
    "IDENTITY_PASSKEYS_ENABLED": "true",
    "IDENTITY_WEBAUTHN_ORIGINS": '["https://www.staging.example.test"]',
    "IDENTITY_OAUTH_REDIRECT_URIS": '["https://api.staging.example.test/api/auth/oauth/callback"]',
    "IDENTITY_GOOGLE_CLIENT_ID": "google-client-id",
    "IDENTITY_GITHUB_CLIENT_ID": "github-client-id",
    "AWS_REGION": "us-west-2",
    "AWS_DEFAULT_REGION": "us-west-2",
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
}
"""A deployed `api` function's environment, with the app secret left to Secrets Manager."""

INIT_PROBE = """
import json, socket, sys
import botocore.session

clients = []
network = []
create_client = botocore.session.Session.create_client


def spy(self, service_name, *args, **kwargs):
    clients.append(service_name)
    return create_client(self, service_name, *args, **kwargs)


def refuse(host, *args, **kwargs):
    network.append(str(host))
    raise OSError("no network during init")


botocore.session.Session.create_client = spy
socket.getaddrinfo = refuse

from starlette.testclient import TestClient

from app.common.composition import api

built = []
api.main(serve=built.append)
app = built[0]
with TestClient(app) as client:
    health = client.get("/health").status_code
def describe(route):
    included = getattr(route, "original_router", None)
    if included is not None:
        return "included:" + ",".join(str(getattr(inner, "path", "")) for inner in included.routes)
    return getattr(route, "path", None) or type(route).__name__
paths = [describe(route) for route in app.routes]
print(json.dumps({"clients": clients, "network": network, "health": health, "paths": paths}))
"""


@pytest.fixture(scope="module")
def deployed_init() -> dict[str, object]:
    """Run the `api` function's whole init, then one readiness probe, as a deployment would.

    Returns:
        The AWS clients built, the hosts resolved, the probe's status and the route order.
    """
    result = subprocess.run(
        [sys.executable, "-c", INIT_PROBE],
        cwd=str(BACKEND),
        env={
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": str(BACKEND),
            "PYTHONDONTWRITEBYTECODE": "1",
            **DEPLOYED_ENV,
        },
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, f"the api init failed:\n{result.stderr}"
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_init_builds_no_aws_client(deployed_init: dict[str, object]) -> None:
    """No boto3 client is built before the first request: KMS, SES and Secrets Manager wait."""
    assert deployed_init["clients"] == []


def test_init_and_the_readiness_probe_make_no_network_call(deployed_init: dict[str, object]) -> None:
    """Init and the first `/health` resolve no host, so neither waits on Secrets Manager or X-Ray."""
    assert deployed_init["network"] == []
    assert deployed_init["health"] == 200


def test_health_is_matched_before_any_domain_route(deployed_init: dict[str, object]) -> None:
    """The `health_router` is the first router included, so the probe builds no domain route's models."""
    paths = deployed_init["paths"]
    assert isinstance(paths, list)
    included = [str(path) for path in paths if str(path).startswith("included:")]
    assert included, paths
    assert "/health" in included[0].removeprefix("included:").split(",")
    assert "/ready" in included[0].removeprefix("included:").split(",")
