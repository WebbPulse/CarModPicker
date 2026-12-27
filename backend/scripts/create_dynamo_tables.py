"""Create the local stack's DynamoDB tables through `webbpulse-tables create-local`.

The shared CLI creates this product's `TABLES` and every identity table, skipping the
identity `users` spec because this product declares its own. This entry point only binds
the CLI to CarModPicker's settings: the `carmodpicker-<APP_ENVIRONMENT>` default prefix,
the endpoint and the region a `.env` file supplies. It stays while the local e2e job's
`table-bootstrap-command` names this path.

Usage (from backend/):
    uv run python scripts/create_dynamo_tables.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from webbpulse.ops import tables  # noqa: E402

from app.common.core.config import Settings, settings  # noqa: E402

SPECS = "app.common.db.dynamo.tables:TABLES"


def arguments(configured: Settings) -> list[str]:
    """The `webbpulse-tables` arguments that create this product's local tables.

    Args:
        configured: The settings naming the endpoint, prefix and region.

    Returns:
        The argument list, without the program name.
    """
    argv = [
        tables.CREATE_LOCAL,
        "--specs",
        SPECS,
        "--import-path",
        str(Path(__file__).resolve().parents[1]),
        "--endpoint-url",
        configured.DYNAMODB_ENDPOINT_URL,
        "--prefix",
        configured.dynamodb_table_prefix,
    ]
    if configured.aws_region:
        argv.extend(["--region", configured.aws_region])
    return argv


def main() -> int:
    """Run `webbpulse-tables create-local` for this product.

    Returns:
        The shared CLI's exit code; it refuses without a local `DYNAMODB_ENDPOINT_URL`.
    """
    return tables.main(arguments(settings))


if __name__ == "__main__":
    sys.exit(main())
