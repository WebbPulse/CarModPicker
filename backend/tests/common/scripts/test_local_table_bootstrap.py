"""`scripts/create_dynamo_tables.py` and `scripts/create_local_e2e_user.py` over `webbpulse-tables`.

Both run against a moto server on localhost, which the shared CLI accepts as a local
endpoint, and the seeded user is read back through this product's own `UserRepository`.
"""

from __future__ import annotations

import socket
from collections.abc import Generator
from typing import Final

import pytest
from moto.server import ThreadedMotoServer
from webbpulse.dynamodb import reset_resource_cache
from webbpulse.ops.tables import EXIT_OK, EXIT_REFUSED

from app.common.core import config as config_module
from app.common.core.config import Settings
from app.common.db.dynamo.tables import TABLES
from app.common.db.dynamo.users import UserRepository
from scripts import create_dynamo_tables, create_local_e2e_user

PREFIX: Final = "carmodpicker-bootstrap"
REGION: Final = "us-west-2"
EMAIL: Final = "e2e-local-user@carmodpicker.com"
PASSWORD: Final = "E2eLocalStackPassw0rd"


def _free_port() -> int:
    """A TCP port nothing is listening on.

    Returns:
        The port.
    """
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _local_settings(endpoint: str) -> Settings:
    """Settings for a local stack at `endpoint`, read from nothing but these values.

    Args:
        endpoint: The DynamoDB endpoint.

    Returns:
        The settings.
    """
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        APP_ENVIRONMENT="local",
        DYNAMODB_ENDPOINT_URL=endpoint,
        DYNAMODB_TABLE_PREFIX=PREFIX,
        AWS_REGION=REGION,
    )


@pytest.fixture
def local_stack(monkeypatch: pytest.MonkeyPatch) -> Generator[Settings]:
    """A moto server on localhost, with the product settings pointed at it.

    Args:
        monkeypatch: Used to swap the settings and fake the credentials.

    Yields:
        The settings the scripts and the repository read.
    """
    port = _free_port()
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port)
    server.start()
    for name, value in (("AWS_ACCESS_KEY_ID", "testing"), ("AWS_SECRET_ACCESS_KEY", "testing")):
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("E2E_USER_EMAIL", EMAIL)
    monkeypatch.setenv("E2E_USER_PASSWORD", PASSWORD)
    configured = _local_settings(f"http://127.0.0.1:{port}")
    for module in (config_module, create_dynamo_tables, create_local_e2e_user):
        monkeypatch.setattr(module, "settings", configured)
    monkeypatch.setattr("app.common.db.dynamo.client.settings", configured)
    reset_resource_cache()
    try:
        yield configured
    finally:
        reset_resource_cache()
        server.stop()


def test_create_arguments_bind_the_product_prefix_and_endpoint() -> None:
    """The create command names this product's specs, prefix, endpoint and region."""
    argv = create_dynamo_tables.arguments(_local_settings("http://localhost:8001"))

    assert argv[0] == "create-local"
    assert argv[argv.index("--specs") + 1] == "app.common.db.dynamo.tables:TABLES"
    assert argv[argv.index("--endpoint-url") + 1] == "http://localhost:8001"
    assert argv[argv.index("--prefix") + 1] == PREFIX
    assert argv[argv.index("--region") + 1] == REGION


def test_the_default_prefix_follows_the_environment() -> None:
    """With no prefix set, the tables take the app's own `carmodpicker-<environment>` prefix."""
    configured = Settings(_env_file=None, APP_ENVIRONMENT="development")  # type: ignore[call-arg]

    argv = create_dynamo_tables.arguments(configured)

    assert argv[argv.index("--prefix") + 1] == "carmodpicker-development"


def test_seed_arguments_carry_the_username_and_never_the_password() -> None:
    """The seed command adds the username this product's `User` needs and leaves the password to the env."""
    argv = create_local_e2e_user.arguments(_local_settings("http://localhost:8001"), EMAIL)

    assert argv[0] == "seed-user"
    assert "username=e2e-local-user" in argv
    assert "username_lower=e2e-local-user" in argv
    assert PASSWORD not in argv


def test_both_refuse_without_a_local_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither command writes anything when no endpoint override is configured."""
    configured = _local_settings("")
    monkeypatch.setattr(create_dynamo_tables, "settings", configured)
    monkeypatch.setattr(create_local_e2e_user, "settings", configured)
    monkeypatch.setenv("E2E_USER_EMAIL", EMAIL)
    monkeypatch.setenv("E2E_USER_PASSWORD", PASSWORD)

    assert create_dynamo_tables.main() == EXIT_REFUSED
    assert create_local_e2e_user.main() == EXIT_REFUSED


def test_bootstrap_creates_the_tables_and_a_user_the_product_reads(local_stack: Settings) -> None:
    """Create then seed, twice over, leaves every table and one verified, non-admin user."""
    from app.common.db.dynamo.client import get_client

    assert create_dynamo_tables.main() == EXIT_OK
    assert create_dynamo_tables.main() == EXIT_OK
    assert create_local_e2e_user.main() == EXIT_OK
    assert create_local_e2e_user.main() == EXIT_OK

    names = set(get_client().list_tables()["TableNames"])
    assert {f"{PREFIX}-{spec.logical_name}" for spec in TABLES} <= names
    assert f"{PREFIX}-credentials" in names

    users = UserRepository()
    user = users.get_by_email(EMAIL)
    assert user is not None
    assert user.username == "e2e-local-user"
    assert user.email_verified is True
    assert user.is_admin is False
    by_username = users.get_by_username("E2E-Local-User")
    assert by_username is not None
    assert by_username.id == user.id
