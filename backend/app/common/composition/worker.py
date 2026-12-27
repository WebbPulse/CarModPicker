"""The single `worker` function: every stream and queue consumer behind one dispatcher.

`run_worker.sh` execs `python -m app.common.composition.worker`. The Web Adapter posts
each SQS or DynamoDB Streams batch to its pass-through path, and the dispatcher hands
the batch to the consumer its `eventSourceARN` is routed to, returning that consumer's
`batchItemFailures` envelope untouched.

Routing is `WORKER_ROUTES`, a JSON list validated at cold start. One source can feed
more than one consumer, which is the users stream today: the account delete cascade and
identity's purge of deleted users. Each of those has its own event source mapping on its
own alias, so such routes name the alias and the dispatcher matches it against the
invoked function ARN the adapter forwards. A batch no route claims is an error, never a
silent success, so its records are retried and then dead-lettered rather than dropped.

Terraform also invokes the worker directly with a `WorkerTask`, an event carrying a
`task` key and no `Records`. Today that is only the car generation seed, which
`terraform/car_generation_seed.tf` runs whenever the seed data changes, so no cold start
pays for it.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Awaitable, Callable, Collection, Mapping
from typing import TYPE_CHECKING, Any, Final, Literal, TypedDict, get_args

from fastapi import Request  # noqa: TC002
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

from app.common.composition.service import SERVICE_NAME_TEMPLATE

if TYPE_CHECKING:  # pragma: no cover
    from fastapi import FastAPI
from http import HTTPStatus

ARN_WITH_VERSION_SEGMENTS: int = 8

logger = logging.getLogger(__name__)

WORKER_ROUTES_ENV: Final = "WORKER_ROUTES"
"""The environment variable holding the JSON list of `WorkerRoute` objects."""

LWA_ERROR_STATUS_CODES_ENV: Final = "AWS_LWA_ERROR_STATUS_CODES"
"""The adapter's list of statuses it reports as a function error rather than a result."""

SERVICE_NAME = SERVICE_NAME_TEMPLATE.format(domain="worker")

ConsumerName = Literal[
    "catalog-votes-consumer",
    "admin-price-alerts-consumer",
    "catalog-part-purge-consumer",
    "users-delete-consumer",
    "identity-user-purge",
]
"""Every consumer the worker can route to, named as the functions it replaces were."""

CONSUMER_NAMES: Final[tuple[ConsumerName, ...]] = get_args(ConsumerName)

SOURCE_ARN_PATTERN: Final = (
    r"^arn:aws[a-z-]*:(dynamodb:[a-z0-9-]+:[0-9]{12}:table/[A-Za-z0-9_.-]+/stream/[^/\s]+"
    r"|sqs:[a-z0-9-]+:[0-9]{12}:[A-Za-z0-9_-]+(\.fifo)?)$"
)
"""A DynamoDB stream ARN or an SQS queue ARN, the two sources the worker is fed by."""

ALIAS_PATTERN: Final = r"^[A-Za-z0-9_-]*[A-Za-z_-][A-Za-z0-9_-]*$"
"""A Lambda alias name: letters, digits, `-` and `_`, and not all digits, which is a version."""

BatchEnvelope = Mapping[str, Any]
"""The `ReportBatchItemFailures` response a consumer returns, passed through as is."""

BatchTarget = Callable[[Mapping[str, Any]], Awaitable[BatchEnvelope]]
"""One consumer, as the dispatcher calls it: the whole event in, its envelope out."""


TASK_KEY: Final = "task"
"""The key that marks an invocation as a `WorkerTask` rather than a batch."""

TaskName = Literal["seed-car-generations"]
"""Every one-off task the worker runs when Terraform invokes it directly."""


class UnroutableBatch(RuntimeError):  # noqa: N818
    """A batch the routing table cannot hand to exactly one consumer."""


class StaleSeedData(RuntimeError):  # noqa: N818
    """The worker's bundled seed data is not the data the task asked it to seed."""


class WorkerTask(BaseModel):
    """A one-off job Terraform invokes the worker with, instead of a batch.

    Attributes:
        task: The job to run.
        seed_data_sha256: The digest of the seed data Terraform was applied from. The
            worker refuses the task unless its own bundled data has the same digest, so
            an invocation that reaches code older than the data fails rather than
            recording stale data as seeded.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task: TaskName
    seed_data_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class TaskResult(TypedDict):
    """What a finished `WorkerTask` answers, which Terraform stores as the invocation result.

    Attributes:
        task: The job that ran.
        seed_data_sha256: The digest of the data it ran against.
    """

    task: TaskName
    seed_data_sha256: str


class WorkerRoute(BaseModel):
    """One event source and the consumer its batches go to.

    Attributes:
        source_arn: The `eventSourceARN` every record of the batch carries.
        consumer: The consumer that handles it.
        alias: The alias the event source mapping invokes. Required when the same
            source feeds more than one consumer; otherwise it may be left unset.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_arn: str = Field(pattern=SOURCE_ARN_PATTERN)
    consumer: ConsumerName
    alias: str | None = Field(default=None, max_length=128, pattern=ALIAS_PATTERN)


class WorkerRoutes(RootModel[list[WorkerRoute]]):
    """The whole routing table, checked so every batch resolves to at most one consumer."""

    @model_validator(mode="after")
    def _unambiguous(self) -> WorkerRoutes:
        """Refuse an empty table, a repeated route, and a shared source without aliases.

        Returns:
            The validated table.

        Raises:
            ValueError: When the table is empty or a batch could match two routes.
        """
        if not self.root:
            msg = "WORKER_ROUTES lists no route, so the worker would refuse every batch."
            raise ValueError(msg)
        seen: set[tuple[str, str | None]] = set()
        per_source: dict[str, list[WorkerRoute]] = {}
        for route in self.root:
            key = (route.source_arn, route.alias)
            if key in seen:
                msg = f"WORKER_ROUTES repeats source {route.source_arn} on alias {route.alias}."
                raise ValueError(msg)
            seen.add(key)
            per_source.setdefault(route.source_arn, []).append(route)
        for source_arn, routes in per_source.items():
            if len(routes) > 1 and any(route.alias is None for route in routes):
                msg = (
                    f"WORKER_ROUTES sends {source_arn} to {len(routes)} consumers, so every one of those "
                    "routes must name the alias its event source mapping invokes."
                )
                raise ValueError(msg)
        return self

    def consumers(self) -> frozenset[ConsumerName]:
        """The consumers at least one route reaches.

        Returns:
            Each routed consumer once.
        """
        return frozenset(route.consumer for route in self.root)

    def resolve(self, source_arn: str, alias: str | None) -> ConsumerName:
        """The consumer a batch from `source_arn`, invoked through `alias`, belongs to.

        A route without an alias claims its source on any alias. A route with one claims
        it only when the invocation came through that alias.

        Args:
            source_arn: The batch's `eventSourceARN`.
            alias: The alias the function was invoked through, or `None` if unqualified.

        Returns:
            The consumer to hand the batch to.

        Raises:
            UnroutableBatch: When no route claims the source on that alias.
        """
        routes = [route for route in self.root if route.source_arn == source_arn]
        if not routes:
            msg = f"No worker route for event source {source_arn}."
            raise UnroutableBatch(msg)
        for route in routes:
            if route.alias is None or route.alias == alias:
                return route.consumer
        msg = (
            f"Event source {source_arn} is routed only on aliases "
            f"{sorted(route.alias or '' for route in routes)}, but this batch arrived on {alias!r}."
        )
        raise UnroutableBatch(msg)


def load_routes(environ: Mapping[str, str]) -> WorkerRoutes:
    """Parse and validate `WORKER_ROUTES` from an environment.

    Args:
        environ: The environment to read, normally `os.environ`.

    Returns:
        The validated routing table.

    Raises:
        RuntimeError: When the variable is unset or empty.
        pydantic.ValidationError: When it is not a valid, unambiguous routing table.
    """
    raw = environ.get(WORKER_ROUTES_ENV, "").strip()
    if not raw:
        msg = f"{WORKER_ROUTES_ENV} is unset, so the worker has no consumer to route a batch to."
        raise RuntimeError(msg)
    return WorkerRoutes.model_validate_json(raw)


def _status_codes(spec: str) -> set[int]:
    """Expand the adapter's status list, such as `500,502-504`, into its codes.

    Args:
        spec: The comma-separated codes and inclusive ranges.

    Returns:
        Every code the list covers.

    Raises:
        ValueError: When an entry is neither a code nor a range.
    """
    codes: set[int] = set()
    for entry in (part.strip() for part in spec.split(",")):
        if not entry:
            continue
        low, _, high = entry.partition("-")
        codes.update(range(int(low), int(high or low) + 1))
    return codes


def require_error_passthrough(environ: Mapping[str, str]) -> None:
    """Refuse to start unless the adapter turns a 500 into a function error.

    Without it the adapter hands a 500's body back as the invocation's result, the
    event source mapping reads that as success, and a batch the worker refused is lost.

    Args:
        environ: The environment to read, normally `os.environ`.

    Raises:
        RuntimeError: When `AWS_LWA_ERROR_STATUS_CODES` is unset, unreadable, or omits 500.
    """
    spec = environ.get(LWA_ERROR_STATUS_CODES_ENV, "")
    try:
        codes = _status_codes(spec)
    except ValueError as exc:
        msg = f"{LWA_ERROR_STATUS_CODES_ENV}={spec!r} is not a list of codes and ranges."
        raise RuntimeError(msg) from exc
    if HTTPStatus.INTERNAL_SERVER_ERROR not in codes:
        msg = f"{LWA_ERROR_STATUS_CODES_ENV} must include 500, or a batch the worker refuses is reported as handled."
        raise RuntimeError(msg)


def invoked_alias(lambda_context: str | None) -> str | None:
    """The alias in the invoked function ARN the adapter forwards in `x-amzn-lambda-context`.

    Args:
        lambda_context: The header's raw JSON, or `None` when absent.

    Returns:
        The qualifier of `invoked_function_arn`, or `None` when it is unqualified or unreadable.
    """
    if not lambda_context:
        return None
    try:
        context = json.loads(lambda_context)
    except ValueError:
        return None
    if not isinstance(context, Mapping):
        return None
    arn = context.get("invoked_function_arn")
    if not isinstance(arn, str):
        return None
    parts = arn.split(":")
    return parts[7] if len(parts) == ARN_WITH_VERSION_SEGMENTS and parts[7] else None


def batch_source(event: Mapping[str, Any]) -> str | None:
    """The one `eventSourceARN` every record of a batch shares.

    Args:
        event: The batch as the event source mapping delivered it.

    Returns:
        The shared source ARN, or `None` for a batch with no records.

    Raises:
        UnroutableBatch: When `Records` is malformed, a record names no source, or the
            records name more than one.
    """
    records = event.get("Records", [])
    if not isinstance(records, list):
        msg = "The batch's Records is not a list."
        raise UnroutableBatch(msg)
    sources: set[str] = set()
    for record in records:
        source = record.get("eventSourceARN") if isinstance(record, Mapping) else None
        if not isinstance(source, str) or not source:
            msg = "A record in the batch carries no eventSourceARN."
            raise UnroutableBatch(msg)
        sources.add(source)
    if len(sources) > 1:
        msg = f"The batch mixes records from {sorted(sources)}."
        raise UnroutableBatch(msg)
    return next(iter(sources), None)


class Dispatcher:
    """Hands each batch to the one consumer the routing table names."""

    def __init__(self, routes: WorkerRoutes, targets: Mapping[ConsumerName, BatchTarget]) -> None:
        """Bind the routing table to the consumers it routes to.

        Args:
            routes: The validated routing table.
            targets: A callable for every consumer the table reaches.

        Raises:
            ValueError: When a routed consumer has no target.
        """
        missing = sorted(routes.consumers() - set(targets))
        if missing:
            msg = f"No target for the routed consumers {missing}."
            raise ValueError(msg)
        self._routes = routes
        self._targets = dict(targets)

    async def dispatch(self, event: Mapping[str, Any], alias: str | None) -> BatchEnvelope:
        """Run one batch through its consumer and return the consumer's envelope as is.

        Args:
            event: The batch as the event source mapping delivered it.
            alias: The alias the function was invoked through.

        Returns:
            The consumer's `batchItemFailures` envelope, or an empty one for a batch
            with no records.

        Raises:
            UnroutableBatch: When the batch cannot be routed to exactly one consumer.
        """
        source = batch_source(event)
        if source is None:
            return {"batchItemFailures": []}
        try:
            consumer = self._routes.resolve(source, alias)
        except UnroutableBatch:
            logger.exception(
                "The worker refused a batch no route claims; the event source mapping will retry it.",
                extra={"event": "worker.unroutable_batch", "event_source_arn": source, "alias": alias},
            )
            raise
        logger.info(
            "Dispatching a batch.",
            extra={"event": "worker.dispatch", "consumer": consumer, "event_source_arn": source},
        )
        return await self._targets[consumer](event)


def run_task(task: WorkerTask) -> TaskResult:
    """Run one `WorkerTask` to completion, letting any failure propagate.

    Args:
        task: The validated task.

    Returns:
        The task's name and the digest of the data it ran against.

    Raises:
        StaleSeedData: When the bundled seed data digests differently from the task's.
    """
    from app.common.seeds.car_generations import seed_data_sha256
    from app.common.seeds.init_cars import init_car_generations

    bundled = seed_data_sha256()
    if bundled != task.seed_data_sha256:
        logger.error(
            "The worker refused a seed task for data it does not carry; the next apply retries it.",
            extra={"event": "worker.stale_seed_data", "requested": task.seed_data_sha256, "bundled": bundled},
        )
        msg = (
            f"Asked to seed data {task.seed_data_sha256}, but this deployment carries {bundled}. "
            "Deploy the code that carries that data, then apply again."
        )
        raise StaleSeedData(msg)
    logger.info("Running a worker task.", extra={"event": "worker.task", "task": task.task})
    init_car_generations()
    return TaskResult(task=task.task, seed_data_sha256=bundled)


def threadpool_target(handle: Callable[[Mapping[str, Any]], BatchEnvelope]) -> BatchTarget:
    """Wrap a consumer's synchronous `handle_batch` so it runs off the event loop.

    Args:
        handle: The consumer's batch handler.

    Returns:
        The handler as a `BatchTarget`.
    """
    from starlette.concurrency import run_in_threadpool

    async def run(event: Mapping[str, Any]) -> BatchEnvelope:
        """Run the handler in the threadpool."""
        return await run_in_threadpool(handle, event)

    return run


def _identity_purge_target() -> BatchTarget:
    """Identity's users-stream purge, as the package's `UserPurge` over this product's flows.

    Built at cold start, so an incomplete `IDENTITY_*` environment stops the worker before
    it takes a batch rather than failing every users-stream record.

    Returns:
        A target running `UserPurge.handle` off the event loop.

    Raises:
        pydantic.ValidationError: When the `IDENTITY_*` environment is incomplete.
    """
    from webbpulse.identity import UserPurge

    from app.common.core.config import settings
    from app.domains.identity.package_glue import build_identity_flows

    return threadpool_target(UserPurge(build_identity_flows(settings)).handle)


def build_target(consumer: ConsumerName) -> BatchTarget:
    """The callable for one consumer, importing only that consumer's domain.

    Args:
        consumer: The consumer to build.

    Returns:
        Its `BatchTarget`.
    """
    if consumer == "catalog-votes-consumer":
        from app.domains.catalog.consumers.votes_entrypoint import handle_batch as votes

        return threadpool_target(votes)
    if consumer == "admin-price-alerts-consumer":
        from app.domains.admin.consumers.price_alerts_entrypoint import handle_batch as price_alerts

        return threadpool_target(price_alerts)
    if consumer == "catalog-part-purge-consumer":
        from app.domains.catalog.consumers.part_purge_entrypoint import handle_batch as part_purge

        return threadpool_target(part_purge)
    if consumer == "users-delete-consumer":
        from app.domains.users.consumers.delete_entrypoint import handle_batch as users_delete

        return threadpool_target(users_delete)
    return _identity_purge_target()


def build_targets(consumers: Collection[ConsumerName]) -> dict[ConsumerName, BatchTarget]:
    """The callables for every routed consumer, and for no other.

    Args:
        consumers: The consumers the routing table reaches.

    Returns:
        A target per consumer.
    """
    return {consumer: build_target(consumer) for consumer in sorted(consumers)}


def build_app(dispatcher: Dispatcher) -> FastAPI:
    """The worker's application: `GET /health` and the events route for batches and tasks.

    Args:
        dispatcher: Routes each batch to its consumer.

    Returns:
        The application the adapter forwards batches to.
    """
    from fastapi import APIRouter, HTTPException
    from starlette.concurrency import run_in_threadpool
    from webbpulse.events import arrived_through_api_gateway, events_path
    from webbpulse.http import LAMBDA_CONTEXT_HEADER, create_app

    app = create_app(
        title="CarModPicker worker",
        service_name=SERVICE_NAME,
        instrument=False,
        openapi_url=None,
    )
    router = APIRouter()

    @router.post(events_path(), include_in_schema=False)
    async def dispatch_events(request: Request) -> JSONResponse:
        """Run a task, or route one batch to its consumer and answer with that consumer's envelope."""
        if arrived_through_api_gateway(request):
            raise HTTPException(status_code=404, detail="Not Found.")
        event = await request.json()
        if not isinstance(event, dict):
            msg = "The invocation is not a batch event."
            raise UnroutableBatch(msg)
        if TASK_KEY in event:
            result = await run_in_threadpool(run_task, WorkerTask.model_validate(event))
            return JSONResponse(dict(result))
        envelope = await dispatcher.dispatch(event, invoked_alias(request.headers.get(LAMBDA_CONTEXT_HEADER)))
        return JSONResponse(dict(envelope))

    app.include_router(router)
    return app


def main(serve: Callable[[FastAPI], None] | None = None) -> None:
    """Validate the routing contract, build only the routed consumers, then serve.

    Args:
        serve: Serves the built application; `webbpulse.lambda_entry.run_uvicorn` when unset.
    """
    from app.common.composition.api import configure_service_tracing
    from app.common.composition.wiring import configure_logging

    configure_logging(service=SERVICE_NAME)
    configure_service_tracing(SERVICE_NAME)
    require_error_passthrough(os.environ)
    routes = load_routes(os.environ)
    dispatcher = Dispatcher(routes, build_targets(routes.consumers()))

    if serve is None:
        from webbpulse.lambda_entry import run_uvicorn

        serve = run_uvicorn
    serve(build_app(dispatcher))


if __name__ == "__main__":
    main()
