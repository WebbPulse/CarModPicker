"""`totp_enabled` on full user reads comes from the identity factor store, never the users row."""

from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from webbpulse.dynamodb import Repository

from app.common.core.config import settings
from app.common.db.dynamo import client as dynamo_client
from app.common.db.dynamo.tables import USERS
from app.common.db.dynamo.users import User as DBUser
from app.common.db.dynamo.users import UserRepository
from tests.conftest import auth_headers_for


def make_user(username: str, *, is_admin: bool = False) -> DBUser:
    """Create a verified user through the repository.

    Args:
        username: The username, also used to build the email.
        is_admin: Whether the user is an admin.

    Returns:
        The stored user.
    """
    return UserRepository().create_user(
        DBUser(username=username, email=f"{username}@example.com", email_verified=True, is_admin=is_admin)
    )


def mark_stale_flag(user_id: UUID) -> None:
    """Set the legacy `totp_enabled` attribute on the raw users row.

    Args:
        user_id: The user whose row carries the stale flag.
    """
    dynamo_client.get_table(USERS).update_item(
        Key={"id": str(user_id)},
        UpdateExpression="SET totp_enabled = :on",
        ExpressionAttributeValues={":on": True},
    )


def give_factor(user_id: UUID, *, activated: bool) -> None:
    """Write a factor row for the user, active or merely enrolled.

    Args:
        user_id: The factor's owner.
        activated: Whether the factor has been confirmed with a first code.
    """
    dynamo_client.get_resource().Table(f"{settings.dynamodb_table_prefix}-totp-factors").put_item(
        Item={
            "user_id": str(user_id),
            "secret_ciphertext": "sealed",
            "secret_nonce": "nonce",
            "wrapped_data_key": "",
            "created_at": "2026-12-01T00:00:00+00:00",
            "activated_at": "2026-12-01T00:01:00+00:00" if activated else "",
            "last_used_step": 0,
        }
    )


def read_me(client: TestClient, user: DBUser) -> dict[str, Any]:
    """Fetch `/users/me` as the user.

    Args:
        client: The test client.
        user: The caller.

    Returns:
        The response body.
    """
    response = client.get(f"{settings.API_STR}/users/me", headers=auth_headers_for(user.id))
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_a_stale_row_flag_without_a_factor_reads_as_not_enabled(client: TestClient, db_session: Any) -> None:
    """The production case: the row says enabled, the factor store holds nothing."""
    user = make_user("stale_flag")
    mark_stale_flag(user.id)

    assert read_me(client, user)["totp_enabled"] is False


def test_an_active_factor_reads_as_enabled(client: TestClient, db_session: Any) -> None:
    """A confirmed factor is the one that gates sign-in, so it reads as enabled."""
    user = make_user("active_factor")
    give_factor(user.id, activated=True)

    assert read_me(client, user)["totp_enabled"] is True


def test_an_enrolled_but_unconfirmed_factor_reads_as_not_enabled(client: TestClient, db_session: Any) -> None:
    """An enrolment never confirmed with a code does not challenge sign-in."""
    user = make_user("pending_factor")
    mark_stale_flag(user.id)
    give_factor(user.id, activated=False)

    assert read_me(client, user)["totp_enabled"] is False


def test_a_new_user_row_carries_no_totp_flag(db_session: Any) -> None:
    """Creating a user no longer writes the attribute that went stale."""
    user = make_user("fresh_row")

    response = dynamo_client.get_table(USERS).get_item(Key={"id": str(user.id)})
    assert "Item" in response
    item = response["Item"]

    assert "totp_enabled" not in item


def test_the_admin_list_reads_every_factor_in_one_batch(
    client: TestClient, db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The admin list derives each flag from the factor store in one call per page, not one per user."""
    admin = make_user("factor_admin", is_admin=True)
    enrolled = make_user("factor_enrolled")
    stale = make_user("factor_stale")
    give_factor(enrolled.id, activated=True)
    mark_stale_flag(stale.id)

    factor_reads: list[int] = []
    original = Repository.batch_get

    def counting_batch_get(self: Repository, keys: Any, **kwargs: Any) -> Any:
        """Record each batch read of the factor table, then perform it."""
        if self.table_name.endswith("-totp-factors"):
            factor_reads.append(len(keys))
        return original(self, keys, **kwargs)

    monkeypatch.setattr(Repository, "batch_get", counting_batch_get)

    response = client.get(f"{settings.API_STR}/users/admin/users", headers=auth_headers_for(admin.id))
    assert response.status_code == 200, response.text

    flags = {item["username"]: item["totp_enabled"] for item in response.json()["items"]}
    assert flags == {"factor_admin": False, "factor_enrolled": True, "factor_stale": False}
    assert factor_reads == [3]
