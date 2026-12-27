"""Seed the local stack's durable e2e user through `webbpulse-tables seed-user`.

The `webbpulse.e2e` suite mints its admin token with the staging KMS key, which a local
stack does not have, so it falls back to the durable user `E2E_USER_EMAIL` and
`E2E_USER_PASSWORD` name. The shared CLI writes that verified, non-admin user and its
password credential. This entry point binds it to CarModPicker's settings and adds the
`username` this product's `User` requires, with the `username_lower` its index reads. It
stays while the local e2e job's `table-bootstrap-command` names this path.

Usage (from backend/):
    E2E_USER_EMAIL=... E2E_USER_PASSWORD=... uv run python scripts/create_local_e2e_user.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from webbpulse.ops import tables  # noqa: E402

from app.common.core.config import Settings, settings  # noqa: E402


def arguments(configured: Settings, email: str) -> list[str]:
    """The `webbpulse-tables` arguments that seed this product's durable e2e user.

    The password is not among them: the shared CLI reads it from `E2E_USER_PASSWORD`.

    Args:
        configured: The settings naming the endpoint, prefix and region.
        email: The address the user signs in with.

    Returns:
        The argument list, without the program name.
    """
    username = email.strip().split("@", 1)[0]
    argv = [
        tables.SEED_USER,
        "--endpoint-url",
        configured.DYNAMODB_ENDPOINT_URL,
        "--prefix",
        configured.dynamodb_table_prefix,
        "--email",
        email,
        "--set",
        f"username={username}",
        "--set",
        f"username_lower={username.lower()}",
    ]
    if configured.aws_region:
        argv.extend(["--region", configured.aws_region])
    return argv


def main() -> int:
    """Run `webbpulse-tables seed-user` for this product.

    Returns:
        The shared CLI's exit code; it refuses without a local `DYNAMODB_ENDPOINT_URL`
        or without `E2E_USER_PASSWORD`.
    """
    return tables.main(arguments(settings, os.environ.get(tables.EMAIL_ENV, "")))


if __name__ == "__main__":
    sys.exit(main())
