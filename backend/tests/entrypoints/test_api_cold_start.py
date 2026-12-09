"""What the `api` function may import before it answers its first request.

The function runs every domain in one process, and its cold start compiles every
module it imports, so a library only one route needs is imported by that route.
"""

from __future__ import annotations

import json
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Dict, List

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


def _probe() -> Dict[str, object]:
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
def loaded_modules() -> List[str]:
    """The modules the built `api` application holds, from one subprocess per test module.

    Returns:
        Every module name loaded once the application is built.
    """
    probe = _probe()
    routes = probe["routes"]
    assert isinstance(routes, int) and routes > 0
    modules = probe["modules"]
    assert isinstance(modules, list)
    return [str(name) for name in modules]


@pytest.mark.parametrize("library", DEFERRED_LIBRARIES)
def test_building_the_api_does_not_import_a_deferred_library(library: str, loaded_modules: List[str]) -> None:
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
