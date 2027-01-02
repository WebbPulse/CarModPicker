"""The browser session tests refuse to run without their setup instead of being skipped."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

HELPER = Path(__file__).resolve().parents[2] / "e2e" / "session_setup.py"


@pytest.fixture(scope="module")
def setup_check() -> ModuleType:
    """The suite's setup check, loaded by path because `e2e` is not a package.

    Returns:
        The loaded module.
    """
    spec = importlib.util.spec_from_file_location("session_setup", HELPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("is_local", [True, False])
def test_a_missing_browser_is_a_problem_everywhere(setup_check: ModuleType, is_local: bool) -> None:
    """No run may pass these tests by having no browser."""
    problem = setup_check.missing_setup(is_local=is_local, browser_problem="not installed", has_temporary_user=True)

    assert "not installed" in problem


def test_a_deployed_run_needs_its_own_user(setup_check: ModuleType) -> None:
    """A deployed run that created no temporary user is refused."""
    problem = setup_check.missing_setup(is_local=False, browser_problem="", has_temporary_user=False)

    assert "temporary user" in problem


@pytest.mark.parametrize(("is_local", "has_temporary_user"), [(True, False), (False, True)])
def test_a_complete_setup_has_no_problem(
    setup_check: ModuleType, is_local: bool, has_temporary_user: bool
) -> None:
    """A local stack uses the user it seeded, and a deployed run the one it created."""
    assert (
        setup_check.missing_setup(is_local=is_local, browser_problem="", has_temporary_user=has_temporary_user) == ""
    )
