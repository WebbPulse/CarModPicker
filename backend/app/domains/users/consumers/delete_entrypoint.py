"""The users domain's account delete cascade consumer.

One function behind two event source mappings: the `users` stream fans a tombstone
onto the `user-delete` queue, and the queue cancels the user's Stripe subscriptions
and drains the cascade across its tables.
"""

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI

from app.common.composition.domains import DOMAINS
from app.common.composition.wiring import configure_logging, configure_tracing

logger = logging.getLogger(__name__)

DOMAIN = DOMAINS["users"]

REPOSITORIES = (
    "oauth_accounts",
    "webauthn_credentials",
    "categories",
    "part_manufacturers",
    "retailers",
    "parts",
    "part_cars",
    "part_listings",
    "part_price_history",
    "part_price_alerts",
    "build_lists",
    "build_list_parts",
    "build_list_phases",
    "build_list_labor_estimates",
    "build_logs",
    "build_log_posts",
    "votes",
    "reports",
)

SERVICE_NAME = f"{DOMAIN.service_name}-delete-consumer"

_repos: Any = None

_sqs: Any = None

_billing: Any = None

_billing_resolved = False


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


def billing_gateway() -> Any:
    """The webbpulse Stripe gateway the cascade cancels with, memoised, or `None`.

    `None` when the stage has no Stripe configuration, logged as an error so a
    production gap is visible rather than silently leaving subscriptions active.
    """
    global _billing, _billing_resolved
    if not _billing_resolved:
        from webbpulse.integrations.stripe import StripeGateway, StripeNotConfigured  # noqa: PLC0415

        from app.domains.users.services.billing_service import load_billing_settings  # noqa: PLC0415

        try:
            _billing = StripeGateway(load_billing_settings())
        except StripeNotConfigured as error:
            logger.error(  # noqa: TRY400
                "User delete consumer: Stripe is not configured; subscriptions will not be cancelled: %s", error
            )
            _billing = None
        _billing_resolved = True
    return _billing


def handle_batch(event: Mapping[str, Any]) -> dict[str, list[dict[str, str]]]:
    """Fan a tombstone onto the work queue, or drain a cascade off it.

    `is_queue_event` decides which by `eventSource`, so both mappings share one path.
    """
    from app.domains.users.consumers.user_delete import handle_queue, handle_stream, is_queue_event  # noqa: PLC0415

    if is_queue_event(event):
        return handle_queue(event, repositories(), billing_gateway())
    return handle_stream(event, sqs_client())


def build_app() -> FastAPI:
    """The consumer's application: shared consumer scaffolding over the batch handler."""
    from webbpulse.events import stream_consumer_app  # noqa: PLC0415

    return stream_consumer_app(
        handle_batch,
        title=f"{DOMAIN.title} delete consumer",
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
