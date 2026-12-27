"""Checks the deployed page a late reader of a verification link lands on.

The token is made up and the address has no account, so nothing is mailed. The whole round
trip, with the mail captured, is `tests/domains/identity/test_expired_verification_link.py`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from undeliverable_mail import mailed_ephemeral_email

if TYPE_CHECKING:
    from playwright.sync_api import Page
    from webbpulse.e2e import E2EEnvironment

REFUSED = "This link has expired or was already used."
REQUESTED = "If that address has an account waiting to be confirmed, a new link is on its way."


@pytest.mark.e2e_writes
def test_a_refused_link_offers_a_new_one(page: Page, e2e_env: E2EEnvironment) -> None:
    """A signed-out visitor sees the refusal, asks for a new link and gets the neutral answer."""
    if e2e_env.is_local:
        pytest.skip("the local stack sends no mail, so the identity package mounts no email routes")
    page.goto("/verify-email?token=not-a-real-token")
    page.get_by_text(REFUSED).wait_for()
    address = mailed_ephemeral_email(e2e_env.environment, f"{e2e_env.run_id}-expired-link")
    page.locator("#email").fill(address)
    page.get_by_role("button", name="Send a new link").click()
    page.get_by_text(REQUESTED).wait_for()
