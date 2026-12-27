"""A user row can never be written with a TOTP seed on it.

The seed lives sealed in the identity package's `totp-factors` table. These tests
prove every write path through `UserRepository`, and through any repository that
declares a forbidden attribute, refuses the legacy plaintext `totp_secret`.
"""

from typing import Any
from uuid import uuid4

import pytest

from app.common.db.dynamo import client as dynamo_client
from app.common.db.dynamo.models import TimestampedDynamoModel
from app.common.db.dynamo.repository import DynamoRepository, ForbiddenAttribute
from app.common.db.dynamo.tables import USERS
from app.common.db.dynamo.users import LEGACY_TOTP_SEED, User, UserRepository

FAKE_SEED = "NOTAREALSEEDVALUE"


class SeedCarrier(TimestampedDynamoModel):
    """A model that declares the forbidden attribute as a field."""

    username: str
    email: str
    totp_secret: str | None = None


class SeedCarrierRepository(DynamoRepository[SeedCarrier]):
    """A repository over the users table that forbids the seed attribute."""

    forbidden_attributes = frozenset({LEGACY_TOTP_SEED})

    def __init__(self) -> None:
        """Bind to the users table."""
        super().__init__(SeedCarrier, USERS)


@pytest.fixture
def users(dynamo_tables: Any) -> UserRepository:
    """A user repository over moto tables.

    Args:
        dynamo_tables: The fixture creating every table under moto.

    Returns:
        The repository.
    """
    del dynamo_tables
    return UserRepository()


@pytest.fixture
def user(users: UserRepository) -> User:
    """One stored user.

    Args:
        users: The repository to create it in.

    Returns:
        The created user.
    """
    suffix = uuid4().hex[:8]
    return users.create_user(User(username=f"rider{suffix}", email=f"rider{suffix}@example.com"))


def _raw_item(user_id: Any) -> dict[str, Any]:
    """The stored users row exactly as DynamoDB holds it.

    Args:
        user_id: The user's id.

    Returns:
        The raw item.
    """
    table = dynamo_client.get_table(USERS)
    response = table.get_item(Key={"id": str(user_id)})
    assert "Item" in response
    return dict(response["Item"])


def test_update_refuses_seed(users: UserRepository, user: User) -> None:
    """A partial update naming the seed raises and leaves the row without it."""
    with pytest.raises(ForbiddenAttribute):
        users.update(user.id, totp_secret=FAKE_SEED)

    assert LEGACY_TOTP_SEED not in _raw_item(user.id)


def test_update_user_refuses_seed(users: UserRepository, user: User) -> None:
    """`update_user` refuses the seed on its plain update path."""
    with pytest.raises(ForbiddenAttribute):
        users.update_user(user.id, totp_secret=FAKE_SEED)

    assert LEGACY_TOTP_SEED not in _raw_item(user.id)


def test_update_user_refuses_seed_in_transaction(users: UserRepository, user: User) -> None:
    """`update_user` refuses the seed when an email change makes it a transaction."""
    with pytest.raises(ForbiddenAttribute):
        users.update_user(user.id, email=f"moved{uuid4().hex[:8]}@example.com", totp_secret=FAKE_SEED)

    stored = _raw_item(user.id)
    assert LEGACY_TOTP_SEED not in stored
    assert stored["email"] == user.email


def test_update_action_refuses_seed(users: UserRepository, user: User) -> None:
    """A transaction update action naming the seed is never built."""
    with pytest.raises(ForbiddenAttribute):
        users.update_action(user.id, totp_secret=FAKE_SEED)


def test_put_of_user_drops_seed(users: UserRepository, user: User) -> None:
    """A user model built from a row carrying the seed stores no seed."""
    payload = {**user.model_dump(), LEGACY_TOTP_SEED: FAKE_SEED}

    users.put(User.model_validate(payload))

    assert LEGACY_TOTP_SEED not in _raw_item(user.id)


def test_put_refuses_seed_field(dynamo_tables: Any) -> None:
    """A model that declares the seed as a field cannot be put or created."""
    del dynamo_tables
    repo = SeedCarrierRepository()
    carrier = SeedCarrier(username="carrier", email="carrier@example.com", totp_secret=FAKE_SEED)

    with pytest.raises(ForbiddenAttribute):
        repo.put(carrier)
    with pytest.raises(ForbiddenAttribute):
        repo.create_action(carrier)
    with pytest.raises(ForbiddenAttribute):
        repo.batch_put([carrier])

    assert "Item" not in dynamo_client.get_table(USERS).get_item(Key={"id": str(carrier.id)})


def test_refusal_names_attribute_not_value(users: UserRepository, user: User) -> None:
    """The error names the attribute and the table, never the value."""
    with pytest.raises(ForbiddenAttribute) as caught:
        users.update(user.id, totp_secret=FAKE_SEED)

    assert caught.value.attributes == (LEGACY_TOTP_SEED,)
    assert FAKE_SEED not in str(caught.value)
    assert FAKE_SEED not in repr(caught.value.args)


def test_repository_without_forbidden_attributes_is_unchanged(users: UserRepository, user: User) -> None:
    """Ordinary user updates still land."""
    updated = users.update(user.id, session_expire_minutes=60)

    assert updated.session_expire_minutes == 60
