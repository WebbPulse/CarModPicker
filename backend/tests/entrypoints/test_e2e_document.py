"""The OpenAPI document `e2e/conftest.py` builds keeps its identity routes whatever the import order.

The post-deploy suite parametrises its coverage and reachability cases from that document at
collection, after pytest has imported the e2e test modules. Each case runs in a fresh
interpreter with no `IDENTITY_*` variable set, as the staging e2e job does, because the app
settings are built once per process.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]

PRINT_AUTH_PATHS = """
paths = conftest.e2e_openapi_document()["paths"]
print("\\n".join(path for path in paths if path.startswith("/api/auth/")))
"""


def _run(script: str) -> subprocess.CompletedProcess[str]:
    """Run a script with `backend` and `backend/e2e` importable and no identity environment.

    Args:
        script: The Python source to run.

    Returns:
        The finished process, with its output captured.
    """
    environment = {name: value for name, value in os.environ.items() if not name.startswith("IDENTITY_")}
    environment["PYTHONPATH"] = os.pathsep.join((str(BACKEND), str(BACKEND / "e2e")))
    environment["E2E_API_BASE_URL"] = "https://api.example.test"
    return subprocess.run(
        [sys.executable, "-c", script], cwd=BACKEND, env=environment, capture_output=True, text=True, check=False
    )


def test_document_keeps_identity_routes_when_a_test_module_imports_the_app_settings() -> None:
    """A test module importing `app` settings before the document is built loses no identity route."""
    result = _run(f"import conftest\nimport app.common.core.config\n{PRINT_AUTH_PATHS}")

    assert result.returncode == 0, result.stderr[-2000:]
    paths = result.stdout.split()
    assert "/api/auth/login" in paths
    assert "/api/auth/oauth/providers" in paths
    assert "/api/auth/passkeys/availability" in paths


def test_document_without_identity_routes_is_refused() -> None:
    """Settings built before the conftest fail the build instead of shrinking the suite."""
    result = _run(f"import app.common.core.config\nimport conftest\n{PRINT_AUTH_PATHS}")

    assert result.returncode != 0
    assert "declares no /api/auth/ route" in result.stderr
