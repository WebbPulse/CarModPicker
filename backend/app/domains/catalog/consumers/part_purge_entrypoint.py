"""The catalog domain's part purge cascade consumer.

One function behind two event source mappings: the `parts` stream fans a tombstone
onto the `part-purge` queue, and the queue drains the related rows.
"""

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI

from app.common.composition.domains import DOMAINS
from app.common.composition.wiring import configure_logging, configure_tracing

DOMAIN = DOMAINS["catalog"]

REPOSITORIES = ("build_list_parts", "votes", "reports", "part_price_alerts")

SERVICE_NAME = f"{DOMAIN.service_name}-part-purge-consumer"

_repos: Any = None

_sqs: Any = None


def repositories() -> Any:
    """The cascade's repositories, memoised for the execution environment.

    Built from `REPOSITORIES` rather than a domain tuple, because no domain
    is this set. Building the bundle constructs no repository.
    """
    global _repos
    if _repos is None:
        from app.common.api.dependencies.repositories import REPOSITORY_REGISTRY  # noqa: PLC0415

        _repos = REPOSITORY_REGISTRY.bundle(REPOSITORIES, name=SERVICE_NAME)
    return _repos


def sqs_client() -> Any:
    """The SQS client the stream half sends with, memoised.

    Built here rather than in the consumer module so a test can replace it
    without patching boto3.
    """
    global _sqs
    if _sqs is None:
        import boto3  # noqa: PLC0415

        from app.common.core.config import settings  # noqa: PLC0415

        _sqs = boto3.client("sqs", region_name=settings.AWS_REGION)
    return _sqs


def handle_batch(event: Mapping[str, Any]) -> dict[str, list[dict[str, str]]]:
    """Fan a tombstone onto the work queue, or drain a cascade off it.

    `is_queue_event` decides which by `eventSource`, so both mappings share one path.
    """
    from app.domains.catalog.consumers.part_purge import handle_queue, handle_stream, is_queue_event  # noqa: PLC0415

    if is_queue_event(event):
        return handle_queue(event, repositories())
    return handle_stream(event, sqs_client())


def build_app() -> FastAPI:
    """The consumer's application: shared consumer scaffolding over the batch handler."""
    from webbpulse.events import stream_consumer_app  # noqa: PLC0415

    return stream_consumer_app(
        handle_batch,
        title=f"{DOMAIN.title} part purge consumer",
        per_record=False,
        service_name=SERVICE_NAME,
    )


def main() -> None:
    """Process-wide setup, then serve. Not run by importing this module."""
    from webbpulse.lambda_entry import run_uvicorn  # noqa: PLC0415

    configure_logging(service=SERVICE_NAME)
    configure_tracing(DOMAIN)

    run_uvicorn(build_app())


app = build_app()


if __name__ == "__main__":
    main()
