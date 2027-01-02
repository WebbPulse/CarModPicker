"""One browser session carried through a sign-in, a page reload and a token refresh.

The shared suite signs in through the real form and opens signed-in pages. This adds the
two steps it does not assert on by name: the session a reload restores, and the refresh the
open page makes by itself once its access token is due. Both answers come from the real
identity service, as this run's own user from the `credentials` fixture, which the shared
plugin creates and deletes on staging.
"""

from __future__ import annotations

import base64
import json
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

import pytest
from session_setup import missing_setup
from webbpulse.e2e.browser import browser_is_available, sign_in

if TYPE_CHECKING:
    from playwright.sync_api import Page, Response, Route
    from webbpulse.e2e import Credentials, E2EEnvironment, EphemeralUser, LoginForm

REFRESH_PATH: Final = "/api/auth/refresh"
"""The identity route that trades the session cookie for an access token."""

SIGNED_IN_PATH: Final = "/profile"
"""A route only a signed-in visitor may stay on."""

LOGIN_PATH: Final = "/api/auth/login"
"""The identity route the sign-in form posts to."""

REFUSAL_TEXT: Final = "We could not confirm which account this is"
"""How the sign-in page opens its message about a token with no readable account."""

SETTLE_MS: Final = 3_000
"""How long a page is watched for a repeat it should not make."""

TOKEN_LIFETIME_MS: Final = 2 * 60 * 60 * 1000
"""Longer than any access token this product issues by default, which is one hour."""


@pytest.fixture(scope="session", autouse=True)
def session_setup(e2e_env: E2EEnvironment, ephemeral_user: EphemeralUser | None) -> None:
    """Fail these tests, before any fixture can skip them, when the run lacks their setup.

    Args:
        e2e_env: The run's environment.
        ephemeral_user: The user this run created, or None where it has none.
    """
    problem = missing_setup(
        is_local=e2e_env.is_local,
        browser_problem=browser_is_available(
            e2e_env.browser_name, headless=e2e_env.headless, channel=e2e_env.browser_channel
        ),
        has_temporary_user=ephemeral_user is not None,
    )
    if problem:
        pytest.fail(problem)


def _without_account(token: str) -> str:
    """The same access token with its subject removed.

    Args:
        token: An access token the identity service issued.

    Returns:
        A token of the same shape that names no account.
    """
    header, payload, signature = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    del claims["sub"]
    altered = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode("ascii")
    return f"{header}.{altered}.{signature}"


def _answer_without_account(route: Route) -> None:
    """Pass a request to the real service and remove the account from the token it answers.

    Args:
        route: The intercepted request.
    """
    answer = route.fetch()
    body = answer.json()
    body["access_token"] = _without_account(body["access_token"])
    route.fulfill(response=answer, json=body)


def _watch(page: Page) -> tuple[list[int], list[str]]:
    """Record the page's refreshes and document loads from now on.

    Args:
        page: The page under test.

    Returns:
        The refresh statuses and the document URLs, both filled in as they happen.
    """
    refreshes: list[int] = []
    documents: list[str] = []
    page.on("response", lambda answer: refreshes.append(answer.status) if _is_refresh(answer) else None)
    page.on("domcontentloaded", lambda loaded: documents.append(loaded.url))
    return refreshes, documents


def _expect_refused(page: Page, login_form: LoginForm, env: E2EEnvironment) -> None:
    """Assert the page is the sign-in page, explaining itself, with nobody signed in.

    Args:
        page: The page under test.
        login_form: The product's login contract.
        env: The run's environment, for the browser timeout.
    """
    page.get_by_text(REFUSAL_TEXT).first.wait_for(state="visible", timeout=env.browser_timeout_ms)
    assert urlsplit(page.url).path == login_form.path
    assert page.locator(login_form.signed_in_marker).count() == 0


def _is_refresh(response: Response) -> bool:
    """Whether a response answers the session refresh.

    Args:
        response: A response the page received.

    Returns:
        True for the answer to `POST /api/auth/refresh`.
    """
    return response.request.method == "POST" and urlsplit(response.url).path == REFRESH_PATH


def _expect_signed_in(page: Page, login_form: LoginForm, env: E2EEnvironment) -> None:
    """Assert the page shows the signed-in header on the protected route.

    Args:
        page: The page under test.
        login_form: The product's login contract, naming the signed-in marker.
        env: The run's environment, for the browser timeout.
    """
    page.locator(login_form.signed_in_marker).first.wait_for(state="visible", timeout=env.browser_timeout_ms)
    page.locator("#youtube_url").wait_for(state="visible", timeout=env.browser_timeout_ms)
    assert urlsplit(page.url).path == SIGNED_IN_PATH


@pytest.mark.e2e_writes
def test_session_survives_a_reload_and_a_token_refresh(
    page: Page, login_form: LoginForm, e2e_env: E2EEnvironment, credentials: Credentials
) -> None:
    """A signed-in page stays signed in over a reload, then over the refresh its own timer makes.

    The browser's clock is moved past the token's lifetime rather than waited out. Only the
    page's timers see that, so the refresh is a real request with a real answer. One refresh
    each time, and no return to the sign-in page, is what shows there is no loop.
    """
    page.clock.install()
    sign_in(page, login_form, e2e_env, credentials)
    page.goto(SIGNED_IN_PATH, wait_until="domcontentloaded")
    _expect_signed_in(page, login_form, e2e_env)

    refreshes, _ = _watch(page)

    page.reload(wait_until="domcontentloaded")
    _expect_signed_in(page, login_form, e2e_env)
    assert refreshes == [200], f"a reload should refresh the session once, and the answers were {refreshes}"

    with page.expect_response(_is_refresh, timeout=e2e_env.browser_timeout_ms):
        page.clock.fast_forward(TOKEN_LIFETIME_MS)
    page.wait_for_timeout(1_000)
    _expect_signed_in(page, login_form, e2e_env)
    assert refreshes == [200, 200], f"the open page should refresh once more, and the answers were {refreshes}"


@pytest.mark.e2e_writes
def test_a_reload_refuses_a_token_that_names_no_account(
    page: Page, login_form: LoginForm, e2e_env: E2EEnvironment, credentials: Credentials
) -> None:
    """A reload whose token names no account ends on the sign-in page, once, with the reason."""
    sign_in(page, login_form, e2e_env, credentials)
    page.goto(SIGNED_IN_PATH, wait_until="domcontentloaded")
    _expect_signed_in(page, login_form, e2e_env)
    page.route(lambda url: urlsplit(url).path == REFRESH_PATH, _answer_without_account)
    refreshes, documents = _watch(page)

    page.reload(wait_until="domcontentloaded")
    _expect_refused(page, login_form, e2e_env)
    page.wait_for_timeout(SETTLE_MS)

    _expect_refused(page, login_form, e2e_env)
    assert refreshes == [200], f"the refused session should not be refreshed again, and the answers were {refreshes}"
    assert len(documents) == 1, f"the page should load once, and it loaded {documents}"


@pytest.mark.e2e_writes
def test_a_sign_in_refuses_a_token_that_names_no_account(
    page: Page, login_form: LoginForm, e2e_env: E2EEnvironment, credentials: Credentials
) -> None:
    """A password sign-in answered with a token that names no account stays put and says why."""
    page.goto(login_form.path, wait_until="networkidle")
    page.route(lambda url: urlsplit(url).path == LOGIN_PATH, _answer_without_account)
    refreshes, documents = _watch(page)

    page.fill(login_form.email, credentials.email)
    page.fill(login_form.password, credentials.password)
    page.click(login_form.submit)
    _expect_refused(page, login_form, e2e_env)
    page.wait_for_timeout(SETTLE_MS)

    _expect_refused(page, login_form, e2e_env)
    assert refreshes == [], f"a refused sign-in should not refresh, and the answers were {refreshes}"
    assert documents == [], f"a refused sign-in should not reload the page, and it loaded {documents}"
