"""User lookups by email and username must not depend on index propagation."""

from typing import Any, Literal

import pytest

from app.common.db.dynamo.repository import DynamoRepository, Page
from app.common.db.dynamo.users import User, UserRepository

LOOKUP_ATTRIBUTES: tuple[Literal["username", "email"], ...] = ("username", "email")


@pytest.fixture
def users(dynamo_tables: Any) -> UserRepository:
    """The user repository over moto backed tables."""
    return UserRepository()


@pytest.fixture
def lagging_index(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every index query answer empty, as an index that has not caught up does."""

    def empty(self: DynamoRepository[User], index: str | None, key_value: Any, **options: Any) -> Page[User]:
        """Answer an empty page."""
        return Page(items=[], next_cursor=None)

    monkeypatch.setattr(UserRepository, "query", empty)


@pytest.fixture
def consistent_flags(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """The consistency each typed get asked for, in call order."""
    flags: list[bool] = []
    original = DynamoRepository.get

    def recording(
        self: DynamoRepository[User], partition_value: Any, sort_value: Any = None, *, consistent: bool = False
    ) -> User | None:
        """Record the flag and read as usual."""
        flags.append(consistent)
        return original(self, partition_value, sort_value, consistent=consistent)

    monkeypatch.setattr(UserRepository, "get", recording)
    return flags


def _lookup(users: UserRepository, attribute: Literal["username", "email"], value: str) -> User | None:
    """Look a user up by the named attribute."""
    return users.get_by_email(value) if attribute == "email" else users.get_by_username(value)


@pytest.mark.usefixtures("lagging_index")
def test_a_new_user_resolves_before_the_index_catches_up(users: UserRepository, consistent_flags: list[bool]) -> None:
    """A login right after signup finds the account by either identifier, in any casing."""
    created = users.create_user(User(username="Fresh", email="Fresh@example.com"))

    by_email = users.get_by_email("fresh@EXAMPLE.com")
    by_username = users.get_by_username("fRESH")

    assert by_email is not None
    assert by_username is not None
    assert by_email.id == by_username.id == created.id
    assert consistent_flags == [True, True]


@pytest.mark.usefixtures("lagging_index")
@pytest.mark.parametrize("attribute", LOOKUP_ATTRIBUTES)
def test_a_changed_value_resolves_before_the_index_catches_up(
    users: UserRepository, attribute: Literal["username", "email"]
) -> None:
    """After repeated changes only the newest value resolves, and the old ones are free."""
    created = users.create_user(User(username="first@example.com", email="first@example.com"))

    users.update_user(created.id, **{attribute: "second@example.com"})
    users.update_user(created.id, **{attribute: "third@example.com"})

    found = _lookup(users, attribute, "third@example.com")
    assert found is not None
    assert found.id == created.id
    assert _lookup(users, attribute, "first@example.com") is None
    assert _lookup(users, attribute, "second@example.com") is None
    assert not users.is_unique_taken(attribute, "first@example.com")
    assert not users.is_unique_taken(attribute, "second@example.com")


def test_update_user_reads_the_current_reservation_consistently(
    users: UserRepository, consistent_flags: list[bool]
) -> None:
    """A stale current row would release the wrong reservation, so both reads are consistent."""
    created = users.create_user(User(username="mover", email="before@example.com"))

    updated = users.update_user(created.id, email="after@example.com")

    assert updated.email == "after@example.com"
    assert consistent_flags == [True, True]


@pytest.mark.parametrize("attribute", LOOKUP_ATTRIBUTES)
@pytest.mark.parametrize("reserved", [True, False])
def test_the_index_answers_when_no_reservation_names_an_owner(
    users: UserRepository, attribute: Literal["username", "email"], reserved: bool
) -> None:
    """A row with no reservation, or an ownerless one, still resolves through the index."""
    created = users.create(User(username="legacy@example.com", email="legacy@example.com"))
    if reserved:
        users.ensure_unique(attribute, "legacy@example.com")

    found = _lookup(users, attribute, "Legacy@example.com")

    assert found is not None
    assert found.id == created.id


@pytest.mark.parametrize("attribute", LOOKUP_ATTRIBUTES)
def test_a_reservation_whose_owner_moved_on_resolves_to_nobody(
    users: UserRepository, attribute: Literal["username", "email"]
) -> None:
    """A reservation never signs a value in as an account that no longer holds it."""
    created = users.create_user(User(username="current@example.com", email="current@example.com"))
    users.ensure_unique(attribute, "stale@example.com", owner_id=str(created.id))

    assert _lookup(users, attribute, "stale@example.com") is None


@pytest.mark.usefixtures("lagging_index")
def test_a_deleted_user_no_longer_resolves(users: UserRepository) -> None:
    """Deleting an account releases both identifiers."""
    created = users.create_user(User(username="leaver", email="leaver@example.com"))

    users.delete_user(created)

    assert users.get_by_email("leaver@example.com") is None
    assert users.get_by_username("leaver") is None
