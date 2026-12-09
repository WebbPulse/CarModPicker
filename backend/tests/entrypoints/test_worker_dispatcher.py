"""The `worker` function's dispatcher: routing by event source, refusal, and envelope passthrough."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List, Mapping

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from webbpulse.http import LAMBDA_CONTEXT_HEADER, REQUEST_CONTEXT_HEADER

from app.common.composition import worker

VOTES_STREAM = "arn:aws:dynamodb:us-west-2:748861776298:table/carmodpicker-staging-votes/stream/2026-01-01T00:00:00.000"
USERS_STREAM = "arn:aws:dynamodb:us-west-2:748861776298:table/carmodpicker-staging-users/stream/2026-01-01T00:00:00.000"
PART_PURGE_QUEUE = "arn:aws:sqs:us-west-2:748861776298:carmodpicker-staging-part-purge"
UNKNOWN_QUEUE = "arn:aws:sqs:us-west-2:748861776298:carmodpicker-staging-unknown"
WORKER_ARN = "arn:aws:lambda:us-west-2:748861776298:function:carmodpicker-staging-worker"

ROUTES = [
    {"source_arn": VOTES_STREAM, "consumer": "catalog-votes-consumer"},
    {"source_arn": PART_PURGE_QUEUE, "consumer": "catalog-part-purge-consumer"},
    {"source_arn": USERS_STREAM, "consumer": "users-delete-consumer", "alias": "live"},
    {"source_arn": USERS_STREAM, "consumer": "identity-user-purge", "alias": "identity-purge"},
]


def _routes(routes: List[Dict[str, Any]] = ROUTES) -> worker.WorkerRoutes:
    """A validated table from plain route dicts."""
    return worker.load_routes({worker.WORKER_ROUTES_ENV: json.dumps(routes)})


def _event(source: str, *ids: str) -> Dict[str, Any]:
    """A batch whose records all come from `source`."""
    return {"Records": [{"eventID": item, "eventSourceARN": source} for item in ids]}


class Recorder:
    """Fake consumers that record the batches they get and answer a fixed envelope."""

    def __init__(self) -> None:
        """Start with no calls recorded."""
        self.calls: List[tuple[str, Mapping[str, Any]]] = []

    def target(self, name: worker.ConsumerName, envelope: Dict[str, Any]) -> worker.BatchTarget:
        """A target named `name` that answers `envelope`."""

        async def run(event: Mapping[str, Any]) -> worker.BatchEnvelope:
            """Record the call and answer the fixed envelope."""
            self.calls.append((name, event))
            return envelope

        return run

    def targets(self, failures: Dict[str, List[Dict[str, str]]] | None = None) -> Dict[Any, worker.BatchTarget]:
        """A target for every consumer, each answering an empty envelope unless told otherwise."""
        return {name: self.target(name, failures or {"batchItemFailures": []}) for name in worker.CONSUMER_NAMES}


def _dispatch(dispatcher: worker.Dispatcher, event: Mapping[str, Any], alias: str | None = None) -> Any:
    """Run one dispatch to completion."""
    return asyncio.run(dispatcher.dispatch(event, alias))


@pytest.mark.unit
def test_a_batch_goes_to_the_consumer_its_source_is_routed_to():
    """Each source reaches only its own consumer."""
    recorder = Recorder()
    dispatcher = worker.Dispatcher(_routes(), recorder.targets())

    _dispatch(dispatcher, _event(VOTES_STREAM, "a"))
    _dispatch(dispatcher, _event(PART_PURGE_QUEUE, "b"))

    assert [name for name, _ in recorder.calls] == ["catalog-votes-consumer", "catalog-part-purge-consumer"]
    assert recorder.calls[0][1] == _event(VOTES_STREAM, "a")


@pytest.mark.unit
def test_a_shared_source_is_split_by_the_invoked_alias():
    """The users stream feeds two consumers, told apart by the alias each mapping invokes."""
    recorder = Recorder()
    dispatcher = worker.Dispatcher(_routes(), recorder.targets())

    _dispatch(dispatcher, _event(USERS_STREAM, "a"), "live")
    _dispatch(dispatcher, _event(USERS_STREAM, "b"), "identity-purge")

    assert [name for name, _ in recorder.calls] == ["users-delete-consumer", "identity-user-purge"]


@pytest.mark.unit
def test_batch_item_failures_pass_through_unchanged():
    """The consumer's envelope is the worker's answer, object for object."""
    envelope = {"batchItemFailures": [{"itemIdentifier": "b"}, {"itemIdentifier": "c"}]}
    recorder = Recorder()
    targets = recorder.targets()
    targets["catalog-votes-consumer"] = recorder.target("catalog-votes-consumer", envelope)
    dispatcher = worker.Dispatcher(_routes(), targets)

    assert _dispatch(dispatcher, _event(VOTES_STREAM, "a", "b", "c")) is envelope


@pytest.mark.unit
@pytest.mark.parametrize(
    ("event", "alias"),
    [
        (_event(UNKNOWN_QUEUE, "a"), None),
        (_event(USERS_STREAM, "a"), None),
        (_event(USERS_STREAM, "a"), "some-other-alias"),
        (
            {
                "Records": [
                    {"eventID": "a", "eventSourceARN": VOTES_STREAM},
                    {"messageId": "b", "eventSourceARN": PART_PURGE_QUEUE},
                ]
            },
            None,
        ),
        ({"Records": [{"eventID": "a"}]}, None),
        ({"Records": "nope"}, None),
    ],
    ids=[
        "unknown-source",
        "shared-source-unqualified",
        "shared-source-wrong-alias",
        "mixed-sources",
        "no-source",
        "malformed",
    ],
)
def test_an_unroutable_batch_is_refused_not_dropped(event, alias):
    """No consumer runs and the dispatch raises, so the mapping retries the batch."""
    recorder = Recorder()
    dispatcher = worker.Dispatcher(_routes(), recorder.targets())

    with pytest.raises(worker.UnroutableBatch):
        _dispatch(dispatcher, event, alias)
    assert recorder.calls == []


@pytest.mark.unit
def test_an_empty_batch_reports_no_failures():
    """A batch with no records has nothing to route or retry."""
    dispatcher = worker.Dispatcher(_routes(), Recorder().targets())

    assert _dispatch(dispatcher, {"Records": []}) == {"batchItemFailures": []}


@pytest.mark.unit
@pytest.mark.parametrize(
    "routes",
    [
        [],
        [{"source_arn": VOTES_STREAM, "consumer": "not-a-consumer"}],
        [{"source_arn": "arn:aws:s3:::bucket", "consumer": "catalog-votes-consumer"}],
        [{"source_arn": VOTES_STREAM, "consumer": "catalog-votes-consumer", "alias": "7"}],
        [{"source_arn": VOTES_STREAM, "consumer": "catalog-votes-consumer", "extra": "x"}],
        [{"source_arn": VOTES_STREAM, "consumer": "catalog-votes-consumer"}] * 2,
        [
            {"source_arn": USERS_STREAM, "consumer": "users-delete-consumer"},
            {"source_arn": USERS_STREAM, "consumer": "identity-user-purge", "alias": "identity-purge"},
        ],
    ],
    ids=[
        "empty",
        "unknown-consumer",
        "not-a-stream-or-queue",
        "version-as-alias",
        "extra-field",
        "repeated",
        "shared-unaliased",
    ],
)
def test_an_ambiguous_or_malformed_table_fails_at_cold_start(routes):
    """Validation rejects any table that could misroute or drop a batch."""
    with pytest.raises(ValidationError):
        _routes(routes)


@pytest.mark.unit
def test_an_unset_table_fails_at_cold_start():
    """A worker with no routes refuses to start rather than refusing every batch."""
    with pytest.raises(RuntimeError, match="WORKER_ROUTES"):
        worker.load_routes({})


@pytest.mark.unit
def test_every_routed_consumer_needs_a_target():
    """The dispatcher refuses to build with a routed consumer it cannot call."""
    targets = Recorder().targets()
    del targets["identity-user-purge"]

    with pytest.raises(ValueError, match="identity-user-purge"):
        worker.Dispatcher(_routes(), targets)


@pytest.mark.unit
@pytest.mark.parametrize("spec", ["500-599", "400,500", "502,500-501"])
def test_the_adapter_must_report_a_500_as_an_error(spec):
    """A status list covering 500 is accepted."""
    worker.require_error_passthrough({worker.LWA_ERROR_STATUS_CODES_ENV: spec})


@pytest.mark.unit
@pytest.mark.parametrize("spec", ["", "502-599", "x"])
def test_a_worker_whose_500s_read_as_success_refuses_to_start(spec):
    """Without 500 in the list a refused batch would be reported as handled."""
    with pytest.raises(RuntimeError, match=worker.LWA_ERROR_STATUS_CODES_ENV):
        worker.require_error_passthrough({worker.LWA_ERROR_STATUS_CODES_ENV: spec})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("header", "alias"),
    [
        (json.dumps({"invoked_function_arn": f"{WORKER_ARN}:identity-purge"}), "identity-purge"),
        (json.dumps({"invoked_function_arn": WORKER_ARN}), None),
        ("not json", None),
        (None, None),
    ],
)
def test_the_alias_is_read_from_the_adapter_context(header, alias):
    """The qualifier of the invoked ARN, or nothing when there is none."""
    assert worker.invoked_alias(header) == alias


def _client(targets: Dict[Any, worker.BatchTarget]) -> TestClient:
    """The worker application over the test table and `targets`."""
    app = worker.build_app(worker.Dispatcher(_routes(), targets))
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.unit
def test_the_events_route_answers_with_the_consumer_envelope():
    """Over HTTP, as the adapter posts it, the body is the consumer's envelope."""
    recorder = Recorder()
    envelope = {"batchItemFailures": [{"itemIdentifier": "b"}]}
    targets = recorder.targets()
    targets["identity-user-purge"] = recorder.target("identity-user-purge", envelope)
    context = {LAMBDA_CONTEXT_HEADER: json.dumps({"invoked_function_arn": f"{WORKER_ARN}:identity-purge"})}

    response = _client(targets).post("/events", json=_event(USERS_STREAM, "a", "b"), headers=context)

    assert response.status_code == 200
    assert response.json() == envelope
    assert [name for name, _ in recorder.calls] == ["identity-user-purge"]


@pytest.mark.unit
def test_the_events_route_fails_an_unroutable_batch():
    """A 500, which the adapter turns into a function error so the batch is retried."""
    recorder = Recorder()

    response = _client(recorder.targets()).post("/events", json=_event(UNKNOWN_QUEUE, "a"))

    assert response.status_code == 500
    assert recorder.calls == []


@pytest.mark.unit
def test_the_events_route_is_hidden_from_the_gateway():
    """A request that came through API Gateway gets a 404."""
    headers = {REQUEST_CONTEXT_HEADER: json.dumps({"requestId": "r"})}

    response = _client(Recorder().targets()).post("/events", json=_event(VOTES_STREAM, "a"), headers=headers)

    assert response.status_code == 404


@pytest.mark.unit
def test_the_worker_answers_the_readiness_check():
    """The adapter polls `/health` before the first invocation."""
    assert _client(Recorder().targets()).get("/health").status_code == 200


@pytest.mark.unit
def test_a_forwarding_target_returns_the_route_body():
    """Identity's purge is reached through its route, and its envelope comes back as is."""
    envelope = {"batchItemFailures": [{"itemIdentifier": "x"}]}
    received: List[Any] = []
    app = FastAPI()

    @app.post("/events")
    async def events(body: Dict[str, Any]) -> Dict[str, Any]:
        """Record the batch and answer the envelope."""
        received.append(body)
        return envelope

    target = worker.forwarding_target(app, "/events")

    assert asyncio.run(target(_event(USERS_STREAM, "x"))) == envelope
    assert received == [_event(USERS_STREAM, "x")]


@pytest.mark.unit
def test_a_forwarding_target_raises_on_a_failed_route():
    """A non-2xx from the route is an error, never an empty envelope."""
    import httpx

    target = worker.forwarding_target(FastAPI(), "/events")

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(target(_event(USERS_STREAM, "x")))


@pytest.mark.unit
@pytest.mark.parametrize(
    "consumer",
    ["catalog-votes-consumer", "admin-price-alerts-consumer", "catalog-part-purge-consumer", "users-delete-consumer"],
)
def test_each_stream_consumer_target_runs_its_handle_batch(consumer, monkeypatch):
    """The four consumer targets call the existing `handle_batch` and return its envelope."""
    modules = {
        "catalog-votes-consumer": "app.domains.catalog.consumers.votes_entrypoint",
        "admin-price-alerts-consumer": "app.domains.admin.consumers.price_alerts_entrypoint",
        "catalog-part-purge-consumer": "app.domains.catalog.consumers.part_purge_entrypoint",
        "users-delete-consumer": "app.domains.users.consumers.delete_entrypoint",
    }
    import importlib

    module = importlib.import_module(modules[consumer])
    envelope = {"batchItemFailures": [{"itemIdentifier": consumer}]}
    seen: List[Mapping[str, Any]] = []

    def handle_batch(event: Mapping[str, Any]) -> Dict[str, Any]:
        """Record the batch and answer a marked envelope."""
        seen.append(event)
        return envelope

    monkeypatch.setattr(module, "handle_batch", handle_batch)
    event = _event(VOTES_STREAM, "a")

    assert asyncio.run(worker.build_target(consumer)(event)) is envelope
    assert seen == [event]


@pytest.mark.unit
def test_the_identity_target_refuses_an_identity_app_without_the_purge_route(monkeypatch):
    """Without its `IDENTITY_*` settings the identity app mounts no purge, and the worker will not start."""
    import app.domains.identity.entrypoint as identity

    monkeypatch.setattr(identity, "build_app", FastAPI)

    with pytest.raises(RuntimeError, match="purge"):
        worker.build_target("identity-user-purge")


@pytest.mark.unit
def test_main_builds_only_the_routed_consumers(monkeypatch):
    """Cold start validates the contract and serves the dispatcher over the routed targets."""
    built: List[str] = []
    monkeypatch.setenv(worker.WORKER_ROUTES_ENV, json.dumps(ROUTES[:2]))
    monkeypatch.setenv(worker.LWA_ERROR_STATUS_CODES_ENV, "500-599")
    monkeypatch.setattr(worker, "build_target", lambda name: built.append(name) or Recorder().target(name, {}))
    served: List[FastAPI] = []

    worker.main(serve=served.append)

    assert sorted(built) == ["catalog-part-purge-consumer", "catalog-votes-consumer"]
    assert len(served) == 1
