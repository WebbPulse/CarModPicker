"""What a deployed run must have before the browser session tests can mean anything.

The shared plugin skips a browser case when no browser is installed, and signs in as a
shared account when this run has no temporary one. Either would let the session tests go
missing from a deployed run while it still reports success.
"""

from __future__ import annotations


def missing_setup(*, is_local: bool, browser_problem: str, has_temporary_user: bool) -> str:
    """Say what the run lacks, or nothing when the session tests can go ahead.

    Args:
        is_local: Whether the run is against a local stack, which seeds its own user.
        browser_problem: Why no browser can be launched, or an empty string.
        has_temporary_user: Whether the run created a user of its own.

    Returns:
        The reason the run cannot prove a browser session, or an empty string.
    """
    if browser_problem:
        return f"the browser session tests need a browser: {browser_problem}"
    if not is_local and not has_temporary_user:
        return (
            "the browser session tests need this run's own temporary user, and none was created. "
            "Check that minting is enabled and the signing key is set for this environment."
        )
    return ""
