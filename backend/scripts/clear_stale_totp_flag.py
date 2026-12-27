"""Remove the stale `totp_enabled` attribute from every user row.

Since CAR-52 the users domain serves `totp_enabled` from the identity package's
`totp-factors` table, the table sign-in actually challenges from, and the `User`
model no longer declares the attribute. Rows written before that still carry it,
and at least one production row says `true` with no factor behind it. Nothing
reads the attribute any more, so this sweep is tidying rather than a fix, but it
removes the last place a reader could take the stale value from.

Dry run by default: it scans and prints counts, writing nothing until `--apply`.
It prints counts only, never a user id, username or email.

Profiles: a dry run only reads DynamoDB, so run it as
`CarModPicker-<Env>/AgentToolkit`. `--apply` writes, so it needs
`CarModPicker-<Env>/AdministratorAccess`.

Idempotent: each removal is conditioned on the attribute still existing, so a
second run finds nothing to remove and a row changed underneath a run is not
touched twice.

`true_without_factor` counts the rows that claimed two-factor sign-in with no
active factor in `totp-factors`, the users the UI misled. After a deploy of
CAR-52 that number is what `totp_enabled = true` with no factor row would have
been; after `--apply` the attribute is gone from every row.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from webbpulse.identity import TOTP_FACTORS_TABLE  # noqa: E402

from app.common.db.dynamo.serialization import UNIQUE_KEY_PREFIX  # noqa: E402
from app.common.db.dynamo.tables import USERS  # noqa: E402

if TYPE_CHECKING:  # pragma: no cover - typing only
    from webbpulse.dynamodb import Repository

STALE_FIELD = "totp_enabled"
ACTIVATED_AT = "activated_at"
FACTOR_KEY = "user_id"

PROFILES: str = (
    "Profiles: a dry run only reads DynamoDB, so run it as CarModPicker-<Env>/AgentToolkit."
    " --apply writes, so it needs CarModPicker-<Env>/AdministratorAccess."
)


@dataclass
class Summary:
    """Counts for one run. Holds no identifier of any user."""

    scanned: int = 0
    with_flag: int = 0
    true_without_factor: int = 0
    removed: int = 0
    vanished: int = 0
    errors: int = 0
    error_types: dict[str, int] = field(default_factory=dict)


def build_repository(
    logical_name: str, prefix: str, endpoint_url: str | None = None, region_name: str | None = None
) -> Repository:
    """The package repository over one table of this environment.

    Args:
        logical_name: The table's logical name, without the prefix.
        prefix: The environment's table prefix.
        endpoint_url: A DynamoDB endpoint override, or None for AWS.
        region_name: The AWS region, or None for boto3's default.

    Returns:
        The repository bound to `<prefix>-<logical_name>`.
    """
    from webbpulse.dynamodb import Repository  # noqa: PLC0415

    return Repository(
        logical_name,
        prefix=prefix,
        endpoint_url=endpoint_url or None,
        region_name=region_name or None,
    )


def iter_flagged_rows(users: Repository) -> Iterator[tuple[str, Any]]:
    """Each user row still carrying the stale attribute, as its id and value.

    Raw items rather than `User` models, because the model no longer declares
    the attribute and a round trip would drop exactly the value this looks for.
    `#unique#` reservation rows are excluded, as `DynamoRepository.scan` does.

    Args:
        users: The users table.

    Yields:
        The row's id and its `totp_enabled` value.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415

    condition = ~Attr(USERS.partition_key.name).begins_with(UNIQUE_KEY_PREFIX) & Attr(STALE_FIELD).exists()
    start_key: dict[str, Any] | None = None
    while True:
        kwargs: dict[str, Any] = {
            "FilterExpression": condition,
            "ProjectionExpression": "#id, #flag",
            "ExpressionAttributeNames": {"#id": USERS.partition_key.name, "#flag": STALE_FIELD},
        }
        if start_key is not None:
            kwargs["ExclusiveStartKey"] = start_key
        response = users.table.scan(**kwargs)
        for item in response.get("Items", []):
            yield str(item[USERS.partition_key.name]), item.get(STALE_FIELD)
        start_key = response.get("LastEvaluatedKey")
        if not start_key:
            return


def count_user_rows(users: Repository) -> int:
    """The number of user rows, excluding reservation rows.

    Args:
        users: The users table.

    Returns:
        How many user rows the table holds.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415

    condition = ~Attr(USERS.partition_key.name).begins_with(UNIQUE_KEY_PREFIX)
    total = 0
    start_key: dict[str, Any] | None = None
    while True:
        kwargs: dict[str, Any] = {"FilterExpression": condition, "Select": "COUNT"}
        if start_key is not None:
            kwargs["ExclusiveStartKey"] = start_key
        response = users.table.scan(**kwargs)
        total += int(response.get("Count", 0))
        start_key = response.get("LastEvaluatedKey")
        if not start_key:
            return total


def active_factor_ids(factors: Repository, user_ids: Iterable[str]) -> set[str]:
    """The subset of `user_ids` holding an active factor, read in batches.

    Args:
        factors: The identity `totp-factors` table.
        user_ids: The users to check.

    Returns:
        The ids whose factor carries an `activated_at`.
    """
    found = factors.get_many(
        list(user_ids), key_attribute=FACTOR_KEY, consistent=True, projection=f"{FACTOR_KEY}, {ACTIVATED_AT}"
    )
    return {user_id for user_id, item in found.items() if item.get(ACTIVATED_AT)}


def remove_flag(users: Repository, user_id: str) -> bool:
    """Remove the attribute from one row, only if it is still there.

    Args:
        users: The users table.
        user_id: The row's id.

    Returns:
        True when the attribute was removed, False when it was already gone.
    """
    from boto3.dynamodb.conditions import Attr  # noqa: PLC0415
    from webbpulse.dynamodb import ConditionFailed  # noqa: PLC0415

    try:
        users.update(
            {USERS.partition_key.name: user_id},
            update_expression="REMOVE #flag",
            expression_names={"#flag": STALE_FIELD},
            condition=Attr(STALE_FIELD).exists(),
        )
    except ConditionFailed:
        return False
    return True


def sweep(users: Repository, factors: Repository, *, apply: bool = False) -> Summary:
    """Count the stale attribute and, with `apply`, remove it from every row.

    Args:
        users: The users table.
        factors: The identity `totp-factors` table.
        apply: Whether to write; without it nothing is changed.

    Returns:
        The counts for the run.
    """
    summary = Summary(scanned=count_user_rows(users))
    flagged = list(iter_flagged_rows(users))
    summary.with_flag = len(flagged)
    claimed = [user_id for user_id, value in flagged if value is True]
    summary.true_without_factor = len(set(claimed) - active_factor_ids(factors, claimed))

    if not apply:
        return summary

    for user_id, _ in flagged:
        try:
            if remove_flag(users, user_id):
                summary.removed += 1
            else:
                summary.vanished += 1
        except Exception as error:  # noqa: BLE001
            summary.errors += 1
            name = type(error).__name__
            summary.error_types[name] = summary.error_types.get(name, 0) + 1
    return summary


def report(summary: Summary, *, apply: bool) -> None:
    """Print the counts, naming no user.

    Args:
        summary: The run's counts.
        apply: Whether the run wrote.
    """
    mode = "applied" if apply else "dry run, nothing written"
    print(f"stale totp_enabled sweep ({mode})")
    print(f"  user rows scanned: {summary.scanned}")
    print(f"  rows carrying totp_enabled: {summary.with_flag}")
    print(f"  rows claiming true with no active factor: {summary.true_without_factor}")
    if apply:
        print(f"  removed: {summary.removed}")
        print(f"  already gone when written: {summary.vanished}")
        print(f"  errors: {summary.errors}")
        for name, count in sorted(summary.error_types.items()):
            print(f"    {name}: {count}", file=sys.stderr)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse the command line; the run is a dry run unless --apply is passed.

    Args:
        argv: The arguments, or None for `sys.argv`.

    Returns:
        The parsed arguments.
    """
    parser = argparse.ArgumentParser(
        description="Remove the stale totp_enabled attribute from every user row. Dry run unless --apply is passed.",
        epilog=PROFILES,
    )
    parser.add_argument(
        "--prefix",
        default=os.environ.get("DYNAMODB_TABLE_PREFIX"),
        help="DynamoDB table prefix (default: $DYNAMODB_TABLE_PREFIX)",
    )
    parser.add_argument(
        "--endpoint-url",
        default=os.environ.get("DYNAMODB_ENDPOINT_URL"),
        help="DynamoDB endpoint (default: $DYNAMODB_ENDPOINT_URL, else AWS)",
    )
    parser.add_argument(
        "--region",
        default=os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION"),
        help="AWS region (default: $AWS_REGION, then $AWS_DEFAULT_REGION, else boto3's)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="actually write; without it the script only prints counts",
    )
    args = parser.parse_args(argv)
    if not args.prefix:
        parser.error("--prefix is required when DYNAMODB_TABLE_PREFIX is not set")
    return args


def main(argv: list[str] | None = None) -> int:
    """Run the sweep and return 1 if any write failed, else 0.

    Args:
        argv: The arguments, or None for `sys.argv`.

    Returns:
        The process exit status.
    """
    args = parse_args(argv)
    users = build_repository(USERS.logical_name, args.prefix, args.endpoint_url, args.region)
    factors = build_repository(TOTP_FACTORS_TABLE, args.prefix, args.endpoint_url, args.region)
    summary = sweep(users, factors, apply=args.apply)
    report(summary, apply=args.apply)
    return 1 if summary.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
