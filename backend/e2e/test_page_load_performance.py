"""Page-load measurements for the CarModPicker pages that need no seeded data.

Each case opens one page cold through the `page_budget` fixture from
`webbpulse.e2e.page_budget`, which throttles the browser to the fixed `slow4g` profile, waits
for the page's usable-content marker, and appends one JSON line per load to
`PERF_RESULTS_PATH` with its ready time, LCP, request count and waterfall depth.

The shared e2e workflow holds the medians to `page-budget.json` beside `pytest.ini`: only
`max_ready_ms` and `max_lcp_ms` are budgeted, and the gate is report-only until a caller sets
`enforce-page-budget`. Request counts and bundle bytes are reported only.

No case seeds anything. The public landing page and build lists catalog are measured
signed out, so they also run on the read-only production suite. The builder is measured
signed in as the run's e2e user, whose own build lists are whatever that user already holds;
it carries `e2e_writes` because it signs in, so a read-only run skips it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest
from webbpulse.e2e.browser import sign_in
from webbpulse.e2e.page_budget import find_budget_file, load_budget_file

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from playwright.sync_api import Browser, BrowserContext, Page, ViewportSize
    from webbpulse.e2e import Credentials, E2EEnvironment, LoginForm
    from webbpulse.e2e.gate import GateCookies
    from webbpulse.e2e.page_budget import PageBudgetHarness

PERF_GROUP: Final = "page-load-performance"
"""The xdist group that keeps every measured load on one worker, one at a time."""

VIEWPORT: Final[ViewportSize] = {"width": 1440, "height": 900}
"""The desktop viewport every measured context opens with."""

READY_TIMEOUT_MS: Final = 60_000
"""How long a throttled page may take to show its usable content before the case fails."""

BUILD_LIST_LINK: Final = "main a[href^='/build-lists/']"
"""A build list card, which links to its detail page."""


def _wait_for_any(page: Page, *selectors: str, text: str) -> None:
    """Wait until any of `selectors`, or the exact `text`, is visible on the page.

    Args:
        page: The page being measured.
        selectors: CSS selectors whose appearance means the data has rendered.
        text: Exact copy the page shows when the data rendered empty.
    """
    locator = page.get_by_text(text, exact=True)
    for selector in selectors:
        locator = locator.or_(page.locator(selector))
    locator.first.wait_for(state="visible", timeout=READY_TIMEOUT_MS)


def home_ready(page: Page) -> None:
    """Return once the landing page's featured builds have loaded, as cards or the empty state.

    Args:
        page: The page being measured.
    """
    _wait_for_any(page, BUILD_LIST_LINK, text="No featured builds yet. Be the first to create one!")


def build_lists_ready(page: Page) -> None:
    """Return once the catalog's build lists have loaded, as cards or the empty state.

    Args:
        page: The page being measured.
    """
    _wait_for_any(page, BUILD_LIST_LINK, text="No build lists found. Try adjusting your search or cost filters.")


def builder_ready(page: Page) -> None:
    """Return once the builder has loaded the user's own build lists.

    `My Build Lists` renders only after the list request succeeds; the spinner and the error
    alert replace it until then.

    Args:
        page: The page being measured.
    """
    page.locator("main").get_by_text("My Build Lists", exact=True).first.wait_for(
        state="visible", timeout=READY_TIMEOUT_MS
    )


@dataclass(frozen=True)
class PageCase:
    """One page to measure.

    Attributes:
        name: The page's name in `page-budget.json` and in the results.
        path: The route to open.
        ready: Returns once the page is usable.
    """

    name: str
    path: str
    ready: Callable[[Page], None]


SIGNED_OUT_PAGES: Final = (
    PageCase(name="home", path="/", ready=home_ready),
    PageCase(name="build_lists", path="/build-lists", ready=build_lists_ready),
)
"""The public pages, measured as an anonymous visitor."""

SIGNED_IN_PAGES: Final = (PageCase(name="builder", path="/builder", ready=builder_ready),)
"""The pages the run's e2e user already reaches, measured signed in."""


def _new_context(browser: Browser, e2e_env: E2EEnvironment, gate_cookies: GateCookies | None) -> BrowserContext:
    """Open a desktop browser context on the web origin, with the staging gate cookies attached.

    Args:
        browser: The run's browser.
        e2e_env: The run's environment.
        gate_cookies: The staging web gate cookies, or None where there is no gate.

    Returns:
        The context.
    """
    context = browser.new_context(base_url=e2e_env.web_base_url, viewport=VIEWPORT)
    if gate_cookies is not None:
        context.add_cookies(gate_cookies.as_playwright_cookies())  # pyright: ignore[reportArgumentType]
    return context


@pytest.fixture(scope="module")
def signed_out_context(
    browser: Browser, e2e_env: E2EEnvironment, gate_cookies: GateCookies | None
) -> Iterator[BrowserContext]:
    """One anonymous browser context shared by the signed-out page cases.

    Args:
        browser: The run's browser.
        e2e_env: The run's environment.
        gate_cookies: The staging web gate cookies, or None where there is no gate.

    Yields:
        The context.
    """
    context = _new_context(browser, e2e_env, gate_cookies)
    try:
        yield context
    finally:
        context.close()


@pytest.fixture(scope="module")
def signed_in_context(
    browser: Browser,
    e2e_env: E2EEnvironment,
    gate_cookies: GateCookies | None,
    login_form: LoginForm,
    credentials: Credentials,
) -> Iterator[BrowserContext]:
    """One browser context signed in as the run's e2e user, shared by the signed-in cases.

    Signing in once keeps the login flow out of the measured navigations. Each case still
    opens a fresh page with a full navigation, so the app boots with an empty cache.

    Args:
        browser: The run's browser.
        e2e_env: The run's environment.
        gate_cookies: The staging web gate cookies, or None where there is no gate.
        login_form: The product's login form locators.
        credentials: The run user's credentials.

    Yields:
        The signed-in context.
    """
    context = _new_context(browser, e2e_env, gate_cookies)
    page = context.new_page()
    sign_in(page, login_form, e2e_env, credentials)
    page.close()
    try:
        yield context
    finally:
        context.close()


def test_every_measured_page_has_a_budget() -> None:
    """`page-budget.json` budgets exactly the pages this module measures, on timings only."""
    found = find_budget_file(Path(__file__).resolve().parent)
    assert found is not None, "no page-budget.json at or above backend/e2e"
    budget = load_budget_file(found)
    measured = {case.name for case in SIGNED_OUT_PAGES + SIGNED_IN_PAGES}
    assert set(budget.pages) == measured
    for name, ceiling in budget.pages.items():
        assert ceiling.max_ready_ms is not None, f"{name} has no max_ready_ms"
        assert ceiling.max_lcp_ms is not None, f"{name} has no max_lcp_ms"
        assert ceiling.max_requests is None, f"{name} budgets request count, which is report-only"
        assert ceiling.max_depth is None, f"{name} budgets waterfall depth, which is report-only"


@pytest.mark.xdist_group(PERF_GROUP)
@pytest.mark.parametrize("case", SIGNED_OUT_PAGES, ids=[case.name for case in SIGNED_OUT_PAGES])
def test_signed_out_page_load(
    case: PageCase, signed_out_context: BrowserContext, page_budget: PageBudgetHarness
) -> None:
    """Each public page is loaded cold several times as an anonymous visitor and recorded.

    Args:
        case: The page to open.
        signed_out_context: The anonymous browser context.
        page_budget: The shared page-load harness.
    """
    page_budget.record(signed_out_context, case.path, case.ready, name=case.name)


@pytest.mark.e2e_writes
@pytest.mark.xdist_group(PERF_GROUP)
@pytest.mark.parametrize("case", SIGNED_IN_PAGES, ids=[case.name for case in SIGNED_IN_PAGES])
def test_signed_in_page_load(case: PageCase, signed_in_context: BrowserContext, page_budget: PageBudgetHarness) -> None:
    """Each signed-in page is loaded cold several times as the run's e2e user and recorded.

    Args:
        case: The page to open.
        signed_in_context: The browser context signed in as the run's e2e user.
        page_budget: The shared page-load harness.
    """
    page_budget.record(signed_in_context, case.path, case.ready, name=case.name)
