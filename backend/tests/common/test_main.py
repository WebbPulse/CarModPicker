"""Covers the root, liveness and readiness endpoints and the lifespan startup switch."""

from collections.abc import Callable
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main as main_module
from app.common.composition.wiring import add_root_routes
from app.common.core.config import settings
from app.common.db.dynamo import client as dynamo_client


def test_read_root(client: TestClient) -> None:
    """The root endpoint names the service and reports it running."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "CarModPicker API"
    assert data["status"] == "running"


def test_health_check(client: TestClient) -> None:
    """The liveness probe reports healthy without touching the database."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "CarModPicker API"
    assert "version" in data


def test_readiness_check(client: TestClient) -> None:
    """The readiness probe reports database reachability rather than liveness."""
    response = client.get("/ready")
    assert response.status_code in (200, 503)
    data = response.json()
    if response.status_code == 200:
        assert data["status"] == "ready"
        assert data["database"] == "up"
    else:
        assert "database" in data or "message" in data


@pytest.mark.parametrize("run_startup_tasks", [True, False])
def test_lifespan_honors_run_startup_tasks(monkeypatch: pytest.MonkeyPatch, run_startup_tasks: bool) -> None:
    """Startup tasks run on lifespan only when RUN_STARTUP_TASKS is set."""
    monkeypatch.setattr(settings, "RUN_STARTUP_TASKS", run_startup_tasks)
    with patch.object(main_module, "run_startup_tasks") as startup:
        with TestClient(main_module.app):
            pass
    assert startup.called is run_startup_tasks


def _root_app(monkeypatch: pytest.MonkeyPatch, probe: Callable[[], bool]) -> TestClient:
    """An app carrying only the root routes, with the readiness probe replaced.

    Args:
        monkeypatch: The fixture used to swap the probe.
        probe: The stand-in for `check_db_ready`.

    Returns:
        A client for that app.
    """
    monkeypatch.setattr(dynamo_client, "check_db_ready", probe)
    app = FastAPI()
    add_root_routes(app)
    return TestClient(app)


def test_health_contract_is_exactly_what_the_adapter_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """`/health` answers 200 without probing the database, with the fixed service and version."""

    def probe() -> bool:
        """Fail the test if liveness touches the database.

        Returns:
            Never returns.

        Raises:
            AssertionError: Always.
        """
        msg = "/health must not probe the database"
        raise AssertionError(msg)

    response = _root_app(monkeypatch, probe).get("/health")

    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("status", "service", "version")} == {
        "status": "healthy",
        "service": "CarModPicker API",
        "version": "1.0.0",
    }
    assert set(body) == {"status", "service", "version", "commit"}


def test_ready_is_200_when_the_database_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """`/ready` reports the database up when the probe passes."""
    response = _root_app(monkeypatch, lambda: True).get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "up"}


def test_ready_is_503_with_retry_after_when_the_database_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """`/ready` answers 503, `Retry-After: 2` and the standard envelope until the database answers."""
    response = _root_app(monkeypatch, lambda: False).get("/ready")

    assert response.status_code == 503
    assert response.headers["retry-after"] == "2"
    assert response.json() == {
        "success": False,
        "message": "Service starting; database not ready. Please retry.",
        "error_code": "SERVICE_UNAVAILABLE",
    }


def test_root_names_the_service_and_its_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    """`/` keeps its body: name, version, status and the docs and health paths."""
    response = _root_app(monkeypatch, lambda: True).get("/")

    assert response.json() == {
        "name": "CarModPicker API",
        "version": "1.0.0",
        "status": "running",
        "docs": "/docs",
        "health": "/health",
    }
