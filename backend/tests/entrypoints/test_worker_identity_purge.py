"""The worker's identity purge, built from the deployed settings shape rather than a stub.

The staging worker crashed at init because it looked for identity's `POST /events` in the
identity application's routes, which Starlette 1.x no longer lists. These tests build the
whole worker composition with every route the `lambda-api` worker is given, then send a
users stream batch through the `identity-purge` alias and check it reaches `UserPurge`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.http import LAMBDA_CONTEXT_HEADER
from webbpulse.testing import FakeKms

from app.common.composition import worker
from tests.domains.identity.test_identity_declared_responses import every_route_env
from tests.domains.identity.test_identity_row5 import private_key as _private_key
from tests.entrypoints.test_worker_dispatcher import PART_PURGE_QUEUE, USERS_STREAM, VOTES_STREAM, WORKER_ARN

private_key = _private_key
identity_env = every_route_env

PART_LISTINGS_STREAM = (
    "arn:aws:dynamodb:us-west-2:748861776298:table/carmodpicker-staging-part_listings/stream/2026-01-01T00:00:00.000"
)
PARTS_STREAM = "arn:aws:dynamodb:us-west-2:748861776298:table/carmodpicker-staging-parts/stream/2026-01-01T00:00:00.000"
USER_DELETE_QUEUE = "arn:aws:sqs:us-west-2:748861776298:carmodpicker-staging-user-delete"

STAGING_ROUTES: list[dict[str, Any]] = [
    {"source_arn": VOTES_STREAM, "consumer": "catalog-votes-consumer", "alias": None},
    {"source_arn": PART_LISTINGS_STREAM, "consumer": "admin-price-alerts-consumer", "alias": None},
    {"source_arn": PARTS_STREAM, "consumer": "catalog-part-purge-consumer", "alias": None},
    {"source_arn": PART_PURGE_QUEUE, "consumer": "catalog-part-purge-consumer", "alias": None},
    {"source_arn": USER_DELETE_QUEUE, "consumer": "users-delete-consumer", "alias": None},
    {"source_arn": USERS_STREAM, "consumer": "users-delete-consumer", "alias": "live"},
    {"source_arn": USERS_STREAM, "consumer": "identity-user-purge", "alias": "identity-purge"},
]
"""Every route `terraform/lambda_api.tf` renders into the staging worker's `WORKER_ROUTES`."""


@pytest.fixture
def staging_worker_env(
    identity_env: None,
    private_key: rsa.RSAPrivateKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The worker's environment as Terraform sets it, with KMS faked and no other AWS client.

    Args:
        identity_env: The `IDENTITY_*` variables the identity function also gets.
        private_key: The key the fake KMS signs with.
        monkeypatch: Sets the variables and fakes `boto3.client`.
    """
    import boto3

    def fake_client(service: str, *args: Any, **kwargs: Any) -> Any:
        """The fake KMS, refusing every other client the worker should not build.

        Args:
            service: The AWS service asked for.
            *args: Ignored positional client arguments.
            **kwargs: Ignored keyword client arguments.

        Returns:
            A fake KMS client.

        Raises:
            AssertionError: When anything but KMS is asked for.
        """
        del args, kwargs
        if service == "kms":
            return FakeKms(private_key)
        msg = f"the worker asked for an unexpected client: {service}"
        raise AssertionError(msg)

    monkeypatch.setattr(boto3, "client", fake_client)
    monkeypatch.delenv("APP_SECRETS_ARN", raising=False)
    monkeypatch.setenv("AWS_LWA_PASS_THROUGH_PATH", "/events")
    monkeypatch.setenv(worker.LWA_ERROR_STATUS_CODES_ENV, "500-599")
    monkeypatch.setenv(worker.WORKER_ROUTES_ENV, json.dumps(STAGING_ROUTES))


@pytest.fixture
def staging_worker(staging_worker_env: None) -> Iterator[FastAPI]:
    """The worker application `main` builds and would serve at cold start.

    Args:
        staging_worker_env: The deployed environment shape.

    Yields:
        The served application.
    """
    served: list[FastAPI] = []
    worker.main(serve=served.append)
    assert len(served) == 1
    return served[0]


def _removed_user(sequence_number: str, user_id: str) -> dict[str, Any]:
    """A users stream `REMOVE` record for `user_id`.

    Args:
        sequence_number: The record's `dynamodb.SequenceNumber`; its `eventID` is a
            distinct id, as Lambda sends it.
        user_id: The deleted user's id.

    Returns:
        The record as the event source mapping delivers it.
    """
    return {
        "eventID": f"evt-{sequence_number}",
        "eventName": "REMOVE",
        "eventSourceARN": USERS_STREAM,
        "dynamodb": {"Keys": {"id": {"S": user_id}}, "SequenceNumber": sequence_number},
    }


def _post_on_alias(app: FastAPI, event: dict[str, Any], alias: str) -> Any:
    """Post a batch to the worker's events route as the adapter does for `alias`.

    Args:
        app: The worker application.
        event: The batch.
        alias: The alias the event source mapping invoked.

    Returns:
        The response.
    """
    headers = {LAMBDA_CONTEXT_HEADER: json.dumps({"invoked_function_arn": f"{WORKER_ARN}:{alias}"})}
    return TestClient(app, raise_server_exceptions=False).post("/events", json=event, headers=headers)


@pytest.mark.unit
def test_the_worker_initialises_with_the_deployed_settings(staging_worker: FastAPI) -> None:
    """Every routed consumer, identity's purge included, builds at cold start."""
    assert TestClient(staging_worker).get("/health").status_code == 200


@pytest.mark.unit
def test_an_identity_purge_batch_reaches_user_purge(staging_worker_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A `REMOVE` on the `identity-purge` alias purges that user through `UserPurge`."""
    import webbpulse.identity as identity_package
    from webbpulse.identity import IdentityFlows, UserPurge

    purged: list[str] = []
    handled: list[Any] = []

    class RecordingPurge(UserPurge):
        """`UserPurge`, recording each batch it handles."""

        def handle(self, event: Any) -> dict[str, list[dict[str, str]]]:
            """Record the batch, then purge it.

            Args:
                event: The batch.

            Returns:
                The purge's envelope.
            """
            handled.append(event)
            return super().handle(event)

    monkeypatch.setattr(identity_package, "UserPurge", RecordingPurge)
    monkeypatch.setattr(IdentityFlows, "purge_user", lambda self, user_id: purged.append(user_id))
    served: list[FastAPI] = []
    worker.main(serve=served.append)
    event = {"Records": [_removed_user("101", "user-1")]}

    response = _post_on_alias(served[0], event, "identity-purge")

    assert response.status_code == 200
    assert response.json() == {"batchItemFailures": []}
    assert purged == ["user-1"]
    assert handled == [event]


@pytest.mark.unit
def test_a_failed_identity_purge_is_reported_as_a_batch_item_failure(
    staging_worker: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A purge that raises names its record, so only that record is retried."""
    from webbpulse.identity import IdentityFlows

    def fail_for_user_2(self: IdentityFlows, user_id: str) -> None:
        """Fail the purge for `user-2` only.

        Args:
            self: The flows.
            user_id: The user being purged.

        Raises:
            RuntimeError: For `user-2`.
        """
        del self
        if user_id == "user-2":
            msg = "purge failed"
            raise RuntimeError(msg)

    monkeypatch.setattr(IdentityFlows, "purge_user", fail_for_user_2)
    event = {"Records": [_removed_user("101", "user-1"), _removed_user("102", "user-2")]}

    response = _post_on_alias(staging_worker, event, "identity-purge")

    assert response.status_code == 200
    assert response.json() == {"batchItemFailures": [{"itemIdentifier": "102"}]}


@pytest.mark.unit
def test_a_users_batch_on_an_unrouted_alias_is_refused(staging_worker: FastAPI) -> None:
    """A users stream batch on neither alias answers 500, so it is retried rather than dropped."""
    response = _post_on_alias(staging_worker, {"Records": [_removed_user("101", "user-1")]}, "other")

    assert response.status_code == 500


@pytest.mark.unit
def test_the_worker_refuses_to_start_without_identity_settings(
    staging_worker_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no issuer the purge cannot be built, and the worker fails at init, not per batch."""
    from pydantic import ValidationError

    monkeypatch.delenv("IDENTITY_ISSUER")

    with pytest.raises(ValidationError):
        worker.main(serve=lambda app: None)
