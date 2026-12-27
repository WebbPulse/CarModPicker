"""Fixtures for the identity migration script tests.

The scripts reach DynamoDB through webbpulse.dynamodb.Repository, so this module pins
AWS_DEFAULT_REGION to match the moto tables and resets the package's cached resource
around every test.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from typing import Any

import pytest
from botocore.client import BaseClient

PREFIX = "test"

REGION = "us-east-1"

READ_OPERATION_PREFIXES = ("BatchGet", "Decrypt", "Describe", "Get", "Head", "List", "Query", "Scan", "TransactGet")


@dataclass
class RecordedOperations:
    """Every AWS API call a test made, as `(service, operation)` pairs in call order.

    Attributes:
        calls: The recorded calls.
    """

    calls: list[tuple[str, str]] = field(default_factory=list)

    def clear(self) -> None:
        """Forget every call recorded so far, such as a test's own seeding writes."""
        self.calls.clear()

    def reads(self) -> list[tuple[str, str]]:
        """The calls that only read.

        Returns:
            The calls whose operation starts with a read prefix.
        """
        return [call for call in self.calls if call[1].startswith(READ_OPERATION_PREFIXES)]

    def writes(self) -> list[tuple[str, str]]:
        """Every call that is not provably a read, so an unknown operation fails closed.

        Returns:
            The calls that are not reads: Put, Update, Delete, BatchWrite,
            TransactWrite, Encrypt, GenerateDataKey and anything else.
        """
        return [call for call in self.calls if not call[1].startswith(READ_OPERATION_PREFIXES)]


@pytest.fixture(autouse=True)
def _package_repository_region(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """Point `webbpulse.dynamodb.Repository` at moto, and never at a cached one."""
    from webbpulse.dynamodb import reset_resource_cache

    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.setenv("AWS_REGION", REGION)
    reset_resource_cache()
    try:
        yield
    finally:
        reset_resource_cache()


@pytest.fixture
def aws_operations(monkeypatch: pytest.MonkeyPatch) -> RecordedOperations:
    """Record every botocore API call made during the test, through any client or resource.

    Returns:
        The recorder. Call `clear()` after seeding so only the script's calls remain.
    """
    recorded = RecordedOperations()
    original: Callable[..., Any] = BaseClient._make_api_call  # type: ignore[attr-defined]

    def record(self: BaseClient, operation_name: str, api_params: Any) -> Any:
        """Record the call and pass it through.

        Args:
            self: The client making the call.
            operation_name: The API operation.
            api_params: Its parameters.

        Returns:
            The original call's result.
        """
        recorded.calls.append((self.meta.service_model.service_name, operation_name))
        return original(self, operation_name, api_params)

    monkeypatch.setattr(BaseClient, "_make_api_call", record)
    return recorded


@pytest.fixture
def credentials_table(dynamo_tables: Any) -> Any:
    """The identity `credentials` table: hash `user_id`, range `credential_type`, no TTL."""
    resource = dynamo_tables
    resource.create_table(
        TableName=f"{PREFIX}-credentials",
        KeySchema=[
            {"AttributeName": "user_id", "KeyType": "HASH"},
            {"AttributeName": "credential_type", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "user_id", "AttributeType": "S"},
            {"AttributeName": "credential_type", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    return resource


@pytest.fixture
def totp_factors_table(dynamo_tables: Any) -> Any:
    """The identity totp-factors table: hash user_id, no range key, and deliberately no TTL.

    The root `dynamo_tables` fixture creates it from the package's own spec, since
    every full user read consults it; this fixture only names the dependency.
    """
    return dynamo_tables
