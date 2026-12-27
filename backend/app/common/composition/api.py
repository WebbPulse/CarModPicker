"""The single `api` function's process: every domain on one application, served for the Web Adapter.

`run.sh` execs `python -m app.common.composition.api`. The application is built here
rather than imported from `app.common.composition.app`, which builds its own at import,
because tracing has to be configured before the middleware stack exists.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from webbpulse.composition import OTLP_ENDPOINT_ENV

from app.common.composition.domains import DOMAINS
from app.common.composition.service import SERVICE_NAME_TEMPLATE
from app.common.composition.wiring import build_domain_app, check_signing_key, configure_logging, run_startup_tasks
from app.common.core.config import settings

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Callable

    from fastapi import FastAPI

SERVICE_NAME = SERVICE_NAME_TEMPLATE.format(domain="api")


def configure_service_tracing(service_name: str) -> bool:
    """Wire OpenTelemetry under one service name, but only when an OTLP endpoint is set.

    The same gate `webbpulse.composition.configure_tracing` applies to a single domain,
    for a process that serves more than one.

    Args:
        service_name: The `service.name` every span carries.

    Returns:
        Whether tracing was configured.
    """
    if not os.environ.get(OTLP_ENDPOINT_ENV, "").strip():
        return False

    from webbpulse.otel import configure_tracing, resolve_sample_ratio

    return configure_tracing(
        service_name,
        environment=settings.environment,
        sample_ratio=resolve_sample_ratio(),
    )


def build_app() -> FastAPI:
    """Every domain's routers and the root routes on one application.

    Returns:
        The composed application the `api` function serves.
    """
    return build_domain_app(list(DOMAINS.values()), startup_tasks=run_startup_tasks)


def main(serve: Callable[[FastAPI], None] | None = None) -> None:
    """Configure logging, tracing and the secrets check, then serve every domain.

    Args:
        serve: Serves the built application; `webbpulse.lambda_entry.run_uvicorn` when
            unset, which binds `AWS_LWA_PORT`.
    """
    configure_logging(service=SERVICE_NAME)
    configure_service_tracing(SERVICE_NAME)
    check_signing_key(list(DOMAINS.values()))

    if serve is None:
        from webbpulse.lambda_entry import run_uvicorn

        serve = run_uvicorn
    serve(build_app())


if __name__ == "__main__":
    main()
