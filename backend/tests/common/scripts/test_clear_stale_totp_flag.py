"""`scripts/clear_stale_totp_flag.py` against moto users and `totp-factors` tables."""

from __future__ import annotations

from typing import Any

import pytest
from uuid6 import uuid7

from app.common.db.dynamo import client as dynamo_client
from app.common.db.dynamo.serialization import unique_lookup_key
from app.common.db.dynamo.tables import USERS
from scripts import clear_stale_totp_flag as script
from tests.common.scripts.conftest import PREFIX, RecordedOperations


@pytest.fixture
def users(totp_factors_table: Any) -> Any:
    """The raw moto `users` table."""
    return dynamo_client.get_resource().Table(f"{PREFIX}-{USERS.logical_name}")


@pytest.fixture
def factors(totp_factors_table: Any) -> Any:
    """The raw moto `totp-factors` table."""
    return dynamo_client.get_resource().Table(f"{PREFIX}-totp-factors")


def make_user(users: Any, **overrides: Any) -> str:
    """Write a users row and return its id.

    Args:
        users: The raw users table.
        **overrides: Attributes to set on the row.

    Returns:
        The new row's id.
    """
    user_id = str(uuid7())
    item: dict[str, Any] = {"id": user_id, "username": f"user-{user_id[:8]}", "email": f"{user_id[:8]}@example.com"}
    item.update(overrides)
    users.put_item(Item=item)
    return user_id


def give_factor(factors: Any, user_id: str, *, activated: bool = True) -> None:
    """Write a factor row for the user.

    Args:
        factors: The raw factor table.
        user_id: The factor's owner.
        activated: Whether the factor is confirmed.
    """
    factors.put_item(Item={"user_id": user_id, "activated_at": "2026-12-01T00:00:00Z" if activated else ""})


def row(users: Any, user_id: str) -> dict[str, Any]:
    """Read one users row back.

    Args:
        users: The raw users table.
        user_id: The row's id.

    Returns:
        The stored item.
    """
    return dict(users.get_item(Key={"id": user_id})["Item"])


def run(apply: bool = False) -> script.Summary:
    """Run the sweep over the moto tables.

    Args:
        apply: Whether to write.

    Returns:
        The run's counts.
    """
    return script.sweep(
        script.build_repository(USERS.logical_name, PREFIX),
        script.build_repository("totp-factors", PREFIX),
        apply=apply,
    )


def test_a_dry_run_counts_and_writes_nothing(users: Any, factors: Any) -> None:
    """The default run reports the stale rows and leaves every row as it was."""
    stale = make_user(users, totp_enabled=True)
    enrolled = make_user(users, totp_enabled=True)
    give_factor(factors, enrolled)
    make_user(users, totp_enabled=False)
    make_user(users)

    summary = run()

    assert (summary.scanned, summary.with_flag, summary.true_without_factor) == (4, 3, 1)
    assert summary.removed == 0
    assert row(users, stale)["totp_enabled"] is True


def test_an_unconfirmed_factor_does_not_excuse_a_true_flag(users: Any, factors: Any) -> None:
    """A pending enrolment does not gate sign-in, so the flag was still a false claim."""
    user_id = make_user(users, totp_enabled=True)
    give_factor(factors, user_id, activated=False)

    assert run().true_without_factor == 1


def test_applying_removes_the_attribute_from_every_row(users: Any, factors: Any) -> None:
    """Applying removes the attribute whatever its value and keeps the rest of the row."""
    stale = make_user(users, totp_enabled=True)
    cleared = make_user(users, totp_enabled=False)

    summary = run(apply=True)

    assert (summary.removed, summary.errors) == (2, 0)
    assert "totp_enabled" not in row(users, stale)
    assert "totp_enabled" not in row(users, cleared)
    assert row(users, stale)["username"].startswith("user-")


def test_a_second_run_finds_nothing(users: Any, factors: Any) -> None:
    """The sweep is idempotent."""
    make_user(users, totp_enabled=True)
    run(apply=True)

    summary = run(apply=True)

    assert (summary.with_flag, summary.removed, summary.true_without_factor) == (0, 0, 0)


def test_reservation_rows_are_not_users(users: Any, factors: Any) -> None:
    """`#unique#` rows are neither counted nor touched."""
    users.put_item(Item={"id": unique_lookup_key("username", "someone"), "owner_id": "x"})
    make_user(users, totp_enabled=True)

    summary = run(apply=True)

    assert (summary.scanned, summary.removed) == (1, 1)


def test_a_row_already_cleared_is_not_written_again(users: Any, factors: Any) -> None:
    """The conditional write reports a row that lost the attribute as gone, not removed."""
    user_id = make_user(users, totp_enabled=True)
    users_repo = script.build_repository(USERS.logical_name, PREFIX)

    assert script.remove_flag(users_repo, user_id) is True
    assert script.remove_flag(users_repo, user_id) is False


def test_the_report_names_no_user(users: Any, factors: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """Output is counts only."""
    user_id = make_user(users, totp_enabled=True)

    script.report(run(), apply=False)

    output = capsys.readouterr()
    assert user_id not in output.out + output.err
    assert "rows claiming true with no active factor: 1" in output.out


def test_main_is_a_dry_run_without_apply(users: Any, factors: Any) -> None:
    """The command line writes nothing unless asked."""
    user_id = make_user(users, totp_enabled=True)

    assert script.main(["--prefix", PREFIX]) == 0
    assert row(users, user_id)["totp_enabled"] is True


def test_a_dry_run_makes_no_write_call(users: Any, factors: Any, aws_operations: RecordedOperations) -> None:
    """With stale flags to remove, the default command line run sends AWS no write."""
    make_user(users, totp_enabled=True)
    give_factor(factors, make_user(users, totp_enabled=True))
    aws_operations.clear()

    assert script.main(["--prefix", PREFIX]) == 0

    assert aws_operations.reads()
    assert aws_operations.writes() == []

    assert script.main(["--prefix", PREFIX, "--apply"]) == 0
    assert aws_operations.writes() == [("dynamodb", "UpdateItem"), ("dynamodb", "UpdateItem")]


def test_help_names_the_profile_for_each_mode(capsys: pytest.CaptureFixture[str]) -> None:
    """`--help` says which AWS profile a dry run and a writing run need."""
    with pytest.raises(SystemExit):
        script.main(["--help"])

    out = " ".join(capsys.readouterr().out.split())
    assert "CarModPicker-<Env>/AgentToolkit" in out
    assert "CarModPicker-<Env>/AdministratorAccess" in out
