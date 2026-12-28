"""Product wiring for the `webbpulse.e2e` post-deploy suite.

Supplies what the plugin cannot know: the merged OpenAPI document the deployed gateway
routes against, the header names `@webbpulse/api-client` sends on a cross origin request,
the cleanup that deletes what an e2e run leaves behind, built on `e2e_cleanup`, and the
browser contract naming the login form, every frontend route and the product journeys the
shared suite drives.

This directory sits outside `tests/` so the unit CI, whose `testpaths` is `tests`, never
collects it. It installs as the `e2e` dependency group alone.
"""

from __future__ import annotations

import os
import warnings
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import pytest
from e2e_cleanup import Phase, delete_tracked, run_cleanup
from webbpulse.e2e import (
    Click,
    ExpectText,
    ExpectUrl,
    ExpectVisible,
    Fill,
    Goto,
    Journey,
    LoginForm,
    RouteSpec,
)

if TYPE_CHECKING:
    from pathlib import Path

    from webbpulse.e2e import E2EEnvironment

pytest_plugins = ["webbpulse.e2e", "webbpulse.e2e.page_budget"]

IDENTITY_PATH_PREFIX = "/api/auth/"

CORS_REQUEST_HEADERS = (
    "authorization",
    "content-type",
    "x-request-id",
    "x-retry-attempt",
)


def _identity_environment() -> dict[str, str]:
    """The `IDENTITY_*` variables that decide which identity routes mount.

    `terraform/lambda_domains.tf` sets these on the deployed identity function, and
    `app/composition/wiring.py` mounts the `webbpulse.identity` router only when
    `IDENTITY_ISSUER` is set, its OAuth routes only when a provider client id is present
    and its passkey routes only when passkeys are enabled. A document built without them
    would omit the 26 `/api/auth` operations the gateway declares route keys for, and the
    coverage group would then pass while saying nothing about any of them.

    The issuer is derived from `E2E_API_BASE_URL` exactly as `terraform/identity.tf`
    renders `local.identity_issuer`, so it describes the stage under test rather than
    whichever environment happened to set `E2E_ISSUER`. No value here is read at run time
    by the deployed code; they only decide which routes the document declares.
    """
    api_base_url = os.environ.get("E2E_API_BASE_URL", "").rstrip("/")
    environment = os.environ.get("E2E_ENVIRONMENT", "staging").strip()
    issuer = os.environ.get("E2E_ISSUER", "").rstrip("/") or f"{api_base_url}/api/auth"
    audience = os.environ.get("E2E_AUDIENCE", "") or f"carmodpicker-{environment}-api"
    return {
        "TESTING": "true",
        "ENABLE_RATE_LIMITING": "false",
        "APP_ENVIRONMENT": environment,
        "SECRET_KEY": os.environ.get("SECRET_KEY", "e2e-openapi-build-only"),
        "IDENTITY_ENVIRONMENT": environment,
        "IDENTITY_ISSUER": issuer,
        "IDENTITY_AUDIENCE": audience,
        "IDENTITY_SIGNING_KEY_ARNS": '["arn:aws:kms:us-west-2:000000000000:key/openapi-build-only"]',
        "IDENTITY_REGISTRATION_ENABLED": "true",
        "IDENTITY_EPHEMERAL_USERS_ENABLED": "true",
        "IDENTITY_PASSKEYS_ENABLED": "true",
        "IDENTITY_GOOGLE_CLIENT_ID": "openapi-build-only",
        "IDENTITY_GITHUB_CLIENT_ID": "openapi-build-only",
        "IDENTITY_OAUTH_REDIRECT_URIS": f'["{issuer}/oauth/callback"]',
    }


os.environ.update(_identity_environment())


def _bind_json_response() -> None:
    """Put `JSONResponse` in the namespace of every module that annotates a route with it.

    `webbpulse.identity.router`, its OAuth and passkey route modules and this product's
    `identity_extension` all import `JSONResponse` inside the function that declares the
    routes, so at module scope the `-> JSONResponse` annotation is an unresolvable forward
    reference and FastAPI raises `PydanticUserError` the moment it builds a response model
    for those operations. The deployed functions never generate their own document, so
    nothing has needed this before. Binding the name is enough to resolve the reference and
    changes no served behaviour.
    """
    from fastapi.responses import JSONResponse  # noqa: PLC0415
    from webbpulse.identity import oauth_routes, passkey_routes, router  # noqa: PLC0415

    from app.domains.identity import extension as identity_extension  # noqa: PLC0415

    for module in (router, oauth_routes, passkey_routes, identity_extension):
        module.JSONResponse = JSONResponse  # type: ignore[attr-defined]


def e2e_openapi_document() -> Mapping[str, Any]:
    """The merged document the deployed gateway sees, built from the product app factory.

    CarModPicker deploys one FastAPI application per domain, and
    `tests/entrypoints/test_route_split.py` pins that the union of the nine equals Root A
    exactly. So Root A, which `app.common.composition.app.build_app` returns, is the merged
    document: one operation per route, each under its own domain's `/api` path, with the
    identity package's `/api/auth` routes included.

    Called at collection time, before any fixture runs, because the coverage and
    reachability groups are parametrised per operation.

    `app.common.core.config` builds its settings once, at import, so the identity
    environment is applied when this conftest is imported. pytest imports it before any test
    module, which leaves a test module free to import `app` at its top.

    Returns:
        The merged OpenAPI document.

    Raises:
        pytest.UsageError: The document declares no identity route, so the run would
            silently leave every `/api/auth` operation untested.
    """
    _bind_json_response()

    from app.common.composition.app import build_app  # noqa: PLC0415

    document = build_app().openapi()
    if not any(path.startswith(IDENTITY_PATH_PREFIX) for path in document["paths"]):
        msg = (
            f"The e2e OpenAPI document declares no {IDENTITY_PATH_PREFIX} route, so the app settings were "
            "built before e2e/conftest.py set the IDENTITY_* environment. Import nothing from `app` ahead of it."
        )
        raise pytest.UsageError(msg)
    return document


@pytest.fixture(scope="session")
def openapi_document() -> Mapping[str, Any]:
    """The same merged document, for the fixtures that take it."""
    return e2e_openapi_document()


@pytest.fixture(scope="session")
def cors_request_headers() -> tuple[str, ...]:
    """The header names `@webbpulse/api-client` sends on every cross origin request.

    Read off `packages/api-client/src/client.ts`, which sets `content-type`,
    `REQUEST_ID_HEADER`, `x-retry-attempt` on a retry and `authorization` when a token is
    held. A gateway allow list missing any one of them rejects the browser's preflight and
    is invisible to a server side probe, which is how `X-Retry-Attempt` shipped missing.
    """
    return CORS_REQUEST_HEADERS


def pytest_e2e_cleanup(env: E2EEnvironment, phase: Phase, created: Sequence[object]) -> str:
    """Undo what a run left behind, signing in only on the local stack.

    A minting run, which is every staging run, signs in as nobody here: `track` deletes each
    resource at test teardown through the run's own ephemeral user, and the plugin deletes
    that user and sweeps stale ones. The local stack cannot mint, so there the hook still
    signs in as its seeded user to sweep stale `e2e-` resources at the start and this run's
    tracked paths at the end. Returns a description of what could not be undone, which the
    plugin surfaces as a warning rather than a failure.
    """
    return run_cleanup(env, phase, created, lambda: _cleanup_client(env))


def _cleanup_client(env: Any) -> Any:
    """A client signed in as the local stack's seeded e2e user, or None when the login failed.

    Only `run_cleanup` calls it, and only when the run cannot mint, so a staging run never
    reads the durable credentials. The hook runs outside the fixture graph, at session start
    before `api` exists and at session end after it has closed, so it builds its own client
    rather than reaching for one.
    """
    from webbpulse.e2e import GATE_HEADER  # noqa: PLC0415
    from webbpulse.e2e.client import DEFAULT_PER_MINUTE, E2EClient  # noqa: PLC0415
    from webbpulse.e2e.identity import login  # noqa: PLC0415

    gate: dict[str, str] = {}
    if env.gate_ssm_parameter:
        import boto3  # noqa: PLC0415

        parameter = (
            boto3.session.Session(region_name=env.aws_region)
            .client("ssm")
            .get_parameter(Name=env.gate_ssm_parameter, WithDecryption=True)
        )
        gate = {GATE_HEADER: str(parameter["Parameter"]["Value"])}

    client = E2EClient(
        base_url=env.api_base_url,
        gate_headers=gate,
        per_minute=DEFAULT_PER_MINUTE,
    )
    try:
        return login(client, env.user_email, env.user_password).client
    except Exception:  # noqa: BLE001
        client.close()
        return None


@pytest.fixture(scope="session")
def e2e_user_id(api: Any) -> str:
    """The signed-in e2e user's own id, for the flows that write against their own account.

    That user is the run's own ephemeral user wherever the run mints, which is every staging
    run, and the local stack's seeded user otherwise.
    """
    response = api.get("/api/users/me")
    if response.status_code != 200:
        pytest.fail(
            f"GET /api/users/me answered {response.status_code} for the signed in e2e user, "
            "so no product flow below could attribute what it creates."
        )
    return str(response.json()["id"])


@pytest.fixture
def track(e2e_env: E2EEnvironment, api: Any, created_resources: list[Any]) -> Iterator[Callable[[str], str]]:
    """Register a created resource's delete path, and delete it when the test tears down.

    The delete goes through `api`, signed in as the resource's owner, while that owner still
    exists: on a minting run the owner is the ephemeral user the plugin deletes at session
    end, after which nothing could sign in to remove what it made. A flow that fails between
    its create and its delete therefore still leaves nothing behind. On the local stack,
    which cannot mint, each path is also appended to `created_resources`, so the session end
    sweep retries anything the teardown could not delete. A teardown delete that fails is
    reported as a warning rather than a failure.
    """
    paths: list[str] = []

    def _track(path: str) -> str:
        """Remember one delete path for this test's teardown."""
        paths.append(path)
        if not e2e_env.mint_enabled:
            created_resources.append(path)
        return path

    yield _track
    for problem in delete_tracked(api, paths):
        warnings.warn(f"{problem}, so the resource was left behind", UserWarning, stacklevel=1)


PUBLIC_ROUTES = (
    ("/", "public"),
    ("/about", "public"),
    ("/privacy-policy", "public"),
    ("/terms-of-service", "public"),
    ("/contact-us", "public"),
    ("/support", "public"),
    ("/pricing", "public"),
    ("/bug-report", "public"),
    ("/search", "public"),
    ("/build-lists", "public"),
    ("/verify-email/confirm", "public"),
    ("/verify-email-change", "public"),
    ("/extension-auth", "public"),
    ("/nonexistent-route-for-404-test", "public"),
)

GUEST_ONLY_ROUTES = (
    ("/login", "guest-only"),
    ("/register", "guest-only"),
    ("/forgot-password", "guest-only"),
)

PROTECTED_ROUTES = (
    ("/profile", "protected"),
    ("/builder", "protected"),
    ("/my-parts", "protected"),
)


def pytest_e2e_login_form(env: Any) -> LoginForm:
    """Where CarModPicker's login form lives and which elements prove the state changed.

    Every locator but one is the plugin's own default, because `Login.tsx` and `Header.tsx`
    carry the conventional `data-testid` attributes. `signed_in_marker` is the header's
    account link, which renders on every authenticated page rather than only on the one
    the sign-in landed on. `signed_out_marker` is the header's login link rather than the
    login submit button, because signing out lands on `/`, where no login form renders.

    `protected_redirect` is left empty so it defaults to `/login`, which is where
    `ProtectedRoute` and `EmailVerifiedRoute` both send an anonymous visitor, and
    `guest_redirect` stays `/`, which is where `GuestRoute` sends a signed-in one.
    """
    return LoginForm(path="/login", signed_out_marker="[data-testid=signed-out]")


def pytest_e2e_routes(env: Any) -> list[RouteSpec]:
    """Every frontend route the app serves, and who is allowed to see it.

    Mirrors the `ALL_ROUTES` table in `frontend/src/test/route-coverage-list.ts`, which is
    the enumeration the frontend's own drift guard holds against `App.tsx`, minus three
    kinds of entry the deployed browser suite cannot assert on:

    - the admin routes, which `App.tsx` wraps in no guard at all and whose pages bounce a
      non-admin to `/` from inside an effect. The e2e user is deliberately not an
      admin, so declaring them `protected` would assert a redirect the router never makes
      and declaring them `public` would assert a page the user may not see.
    - the parameterised routes, whose ids the coverage list fills with all-zero UUIDs that
      resolve to nothing on a real stage, so the page renders its own not-found state.
    - `/_kitchen-sink`, which is mounted only under `import.meta.env.DEV` and does not
      exist in a deployed bundle.

    `/checkout` and `/verify-email` are left out for the same reason as the admin pages:
    the first redirects to `/` whenever the premium system is disabled, and the second is
    behind `VerifyEmailRoute`, which bounces the e2e user because their address is already
    verified.

    No route overrides the root locator. The app mounts on `#root`, the first of the
    plugin's own candidates, and the render check asks only whether that mount point has
    children, which is what separates a painted page from the shipped blank one a 200
    cannot see. Naming a heading instead would assert content the check is not for and
    would fail on the auth pages, which render their title as an `h2` through `AuthCard`.
    """
    declared = PUBLIC_ROUTES + GUEST_ONLY_ROUTES + PROTECTED_ROUTES
    return [RouteSpec(path=path, access=access) for path, access in declared]


def pytest_e2e_journeys(env: Any) -> list[Journey]:
    """Short flows through the real CarModPicker UI, one read only and one mutating.

    The catalog journey is the read path a signed-out visitor takes: the header's own
    navigation to the build lists catalog, which has to fetch and paint a list from the
    deployed API rather than only serve the shell.

    The social links journey is the write path, and it writes the one thing the signed-in
    e2e user owns outright: a URL on their own profile. Creating a build list through the
    UI would need the three cascading make, model and generation selects, whose options
    come from whatever the stage's catalog happens to hold, so it would fail on the data
    rather than on the app. The marker carries `{run_id}`, so a value left behind is
    recognisable.

    It declares `mutates=False` and records nothing because it creates no resource: the
    write lands on the signed-in user's own row, which on staging is the run's ephemeral user
    that the plugin deletes, and on the local stack is a seeded user that lives only as long
    as the stack. Being `signed_in` is enough for the plugin to skip it on a read-only run.
    """
    return [
        Journey(
            name="browse the build lists catalog",
            signed_in=False,
            steps=[
                Goto("/"),
                Click("header a[href='/build-lists']"),
                ExpectUrl("/build-lists"),
                ExpectText("main h1", "Build Lists Catalog"),
                ExpectVisible("main h1"),
            ],
        ),
        Journey(
            name="update the profile social links",
            signed_in=True,
            steps=[
                Goto("/profile"),
                ExpectVisible("#youtube_url"),
                Fill("#youtube_url", "https://youtube.com/@e2e-{run_id}"),
                Click("form:has(#youtube_url) button[type=submit]"),
                ExpectText("main", "Social links updated successfully!"),
            ],
        ),
    ]


@pytest.fixture(scope="session")
def browser_artifacts_dir(e2e_env: E2EEnvironment, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Where browser traces and screenshots go: a pytest temporary directory outside `backend/`.

    Overrides the `webbpulse.e2e.browser` fixture of the same name and scope for SEC-88.
    Playwright traces carry the signed staging gate cookies, form values and session tokens,
    and the shared `e2e.yml@v3` uploads `backend/e2e-browser-artifacts` as a public artifact
    with no way to turn that off, so nothing may be written there. `E2E_BROWSER_ARTIFACTS_DIR`
    is ignored for the same reason. webbpulse 0.246.0 scrubs a trace's data, but not its
    screencast frames or the screenshots. This override stays until the shared
    scanned-upload step (PLAT-1014, WebbPulse/.github #269, release 3.185.0) is released and
    CarModPicker calls it, and is removed in a PR that goes to SEC for review.

    Args:
        e2e_env: The environment under test, taken so the signature matches the plugin's.
        tmp_path_factory: pytest's session temporary directory factory.

    Returns:
        A fresh directory under pytest's base temporary directory.
    """
    del e2e_env
    return tmp_path_factory.mktemp("e2e-browser-artifacts")
