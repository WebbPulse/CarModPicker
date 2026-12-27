"""`is_production`, `is_deployed` and the behaviour that branches on them, per environment.

Staging is a deployment but not production: it keeps every piece of hardening production
has, while `is_production` means production only, as the base settings define it.
"""

from collections.abc import Iterable
from typing import Any

import pytest

from app.common.composition import wiring
from app.common.core.config import Settings


def _settings(**overrides: object) -> Settings:
    """Build a Settings instance from overrides with no env file.

    Args:
        **overrides: Field values passed to the constructor by alias.

    Returns:
        The constructed settings.
    """
    return Settings(_env_file=None, SECRET_KEY="x", **overrides)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("app_environment", "debug", "is_production", "is_deployed"),
    [
        ("production", False, True, True),
        ("prod", False, True, True),
        ("staging", False, False, True),
        ("development", False, False, False),
        ("development", True, False, False),
        ("local", False, False, False),
        ("test", False, False, False),
        ("staging", True, False, True),
        ("production", True, True, True),
    ],
)
def test_environment_flags(app_environment: str, debug: bool, is_production: bool, is_deployed: bool) -> None:
    """Only production is production; staging and production are deployments even with DEBUG on."""
    s = _settings(APP_ENVIRONMENT=app_environment, DEBUG=debug)
    assert s.is_production is is_production
    assert s.is_deployed is is_deployed


@pytest.mark.parametrize(
    ("app_environment", "debug", "secure"),
    [
        ("production", False, True),
        ("staging", False, True),
        ("development", False, False),
        ("development", True, False),
    ],
)
def test_secure_cookies_follow_deployment(app_environment: str, debug: bool, secure: bool) -> None:
    """Staging sets the Secure cookie flag just as production does; a local run does not."""
    assert _settings(APP_ENVIRONMENT=app_environment, DEBUG=debug).secure_cookies is secure


@pytest.mark.parametrize(
    ("app_environment", "debug", "strict"),
    [
        ("production", False, True),
        ("staging", False, True),
        ("development", True, False),
    ],
)
def test_check_signing_key_is_strict_on_every_deployment(
    monkeypatch: pytest.MonkeyPatch, app_environment: str, debug: bool, strict: bool
) -> None:
    """A missing secret refuses startup on staging and production, and only warns locally."""
    captured: dict[str, Any] = {}

    def fake_check_secrets(domains: Iterable[Any], settings: Any, **kwargs: Any) -> tuple[str, ...]:
        """Record the keyword arguments the wiring passes.

        Args:
            domains: The served domains.
            settings: The settings checked.
            **kwargs: The keyword arguments under test.

        Returns:
            No checked names.
        """
        captured.update(kwargs)
        return ()

    monkeypatch.setattr(wiring, "settings", _settings(APP_ENVIRONMENT=app_environment, DEBUG=debug))
    monkeypatch.setattr(wiring, "check_secrets", fake_check_secrets)

    wiring.check_signing_key(())

    assert captured.get("strict") is strict
