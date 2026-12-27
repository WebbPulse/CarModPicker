"""The post-deploy suite never makes an undeliverable address on a stage that would mail it."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

E2E_DIRECTORY = Path(__file__).resolve().parents[2] / "e2e"
HELPER = E2E_DIRECTORY / "undeliverable_mail.py"


@pytest.fixture(scope="module")
def helper() -> ModuleType:
    """The suite's address helper, loaded by path because `e2e` is not a package."""
    spec = importlib.util.spec_from_file_location("undeliverable_mail", HELPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("environment", ["production", "Production", " production ", "prod", "preview", ""])
def test_a_stage_that_could_deliver_is_refused(helper: ModuleType, environment: str) -> None:
    """Production, and any stage not known to refuse the message, gets no address."""
    with pytest.raises(helper.UndeliverableRecipientError):
        helper.mailed_ephemeral_email(environment, "run-1")


@pytest.mark.parametrize("environment", ["staging", "local"])
def test_a_stage_that_never_delivers_keeps_its_coverage(helper: ModuleType, environment: str) -> None:
    """Staging and the local stack still get the address the ephemeral delete route accepts."""
    assert helper.mailed_ephemeral_email(environment, "run-1") == "e2e-run-1@e2e.invalid"


def test_no_other_e2e_module_makes_an_undeliverable_address() -> None:
    """Every other module goes through the helper, so un-skipping a test cannot bypass it."""
    makes_address = re.compile(r"\bephemeral_email\b|@[\w.-]*\.invalid\b(?!`)")
    offenders = [
        path.name
        for path in sorted(E2E_DIRECTORY.rglob("*.py"))
        if path != HELPER and makes_address.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
