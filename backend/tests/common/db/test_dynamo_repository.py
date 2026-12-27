"""Tests for the generic DynamoDB repository over moto backed tables.

Covers CRUD, conditions, index queries, cursors, batches, uniqueness and transactions.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from boto3.dynamodb.conditions import Attr
from webbpulse.dynamodb import ConditionFailed, ItemNotFound, TransactionCanceled, encode_start_key

from app.common.core.config import settings
from app.common.db.dynamo.models import DynamoModel, TimestampedDynamoModel
from app.common.db.dynamo.repository import (
    DynamoRepository,
    RangeCondition,
    decode_cursor,
    encode_cursor,
    transact_write,
)
from app.common.db.dynamo.tables import PART_CARS, USERS, VOTES, CarTableSpec, gsi

WIDGETS = CarTableSpec(
    logical_name="widgets",
    gsis=(gsi("owner_id", "created_at"), gsi("name_lower")),
    lowercase_mirrors=(("name", "name_lower"),),
)


class Widget(TimestampedDynamoModel):
    """A timestamped model with an owner index and a lowercase name mirror."""

    name: str
    owner_id: str
    score: int = 0
    note: str | None = None
    tags: list[str] = []  # noqa: RUF012


class User(TimestampedDynamoModel):
    """A minimal timestamped user model for unique lookup tests."""

    username: str
    email: str


class Vote(TimestampedDynamoModel):
    """A timestamped vote model used for transactional uniqueness."""

    user_id: str
    entity_type: str
    entity_id: str
    vote_type: str


class PartCar(DynamoModel):
    """A composite key model with no timestamps."""

    part_id: str
    car_id: str


@pytest.fixture
def widgets(dynamo_tables: Any) -> DynamoRepository[Widget]:
    """A repository over a freshly created widgets table."""
    dynamo_tables.create_table(**WIDGETS.create_table_request(settings.dynamodb_table_prefix))
    return DynamoRepository(Widget, WIDGETS)


@pytest.fixture
def users(dynamo_tables: Any) -> DynamoRepository[User]:
    """A repository over the shared users table."""
    return DynamoRepository(User, USERS)


def make_widgets(owner_id: str, count: int) -> list[Widget]:
    """Build the requested number of widgets for one owner with ascending timestamps."""
    base = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        Widget(name=f"w{i}", owner_id=owner_id, score=i, created_at=base + timedelta(minutes=i)) for i in range(count)
    ]


def test_create_get_update_delete(widgets: DynamoRepository[Widget]) -> None:
    """An item round trips through create, get, update and delete."""
    widget = widgets.create(Widget(name="Alpha", owner_id="o1", note="hi", tags=["x"]))
    assert widgets.get(widget.id) == widget
    assert widgets.get_or_raise(widget.id).name == "Alpha"

    updated = widgets.update(widget.id, name="Beta", score=3, note=None)
    assert updated.name == "Beta"
    assert updated.score == 3
    assert updated.note is None
    assert updated.updated_at > widget.updated_at
    assert widgets.query("name_lower-index", "beta").items == [updated]
    assert widgets.query("name_lower-index", "alpha").items == []

    widgets.delete(widget.id)
    assert widgets.get(widget.id) is None
    with pytest.raises(ItemNotFound):
        widgets.get_or_raise(widget.id)
    with pytest.raises(ItemNotFound):
        widgets.delete(widget.id, must_exist=True)


def test_update_missing_item_raises(widgets: DynamoRepository[Widget]) -> None:
    """Updating an item that does not exist raises not found."""
    with pytest.raises(ItemNotFound):
        widgets.update("nope", name="x")


def test_update_rejects_key_attributes(widgets: DynamoRepository[Widget]) -> None:
    """An update naming a key attribute is refused."""
    widget = widgets.create(Widget(name="a", owner_id="o"))
    with pytest.raises(ValueError, match="cannot update key attribute 'id'"):
        widgets.update(widget.id, id="other")


def test_update_rejects_composite_key_sources(dynamo_tables: Any) -> None:
    """An update naming a composite key source attribute is refused."""
    votes = DynamoRepository(Vote, VOTES)
    vote = votes.create(Vote(user_id="u", entity_type="part", entity_id="p", vote_type="upvote"))
    with pytest.raises(ValueError, match="updating \\('entity_type', 'entity_id'\\)"):
        votes.update(vote.id, entity_id="other")


def test_create_rejects_duplicate_id(widgets: DynamoRepository[Widget]) -> None:
    """Creating an item whose id already exists fails the condition."""
    widget = widgets.create(Widget(name="a", owner_id="o"))
    with pytest.raises(ConditionFailed):
        widgets.create(Widget(id=widget.id, name="b", owner_id="o"))
    assert widgets.put(Widget(id=widget.id, name="b", owner_id="o")).name == "b"


def test_failed_conditions_carry_the_item_key(widgets: DynamoRepository[Widget]) -> None:
    """A lost create, a missing update and a missing must-exist delete each name the key they hit."""
    widget = widgets.create(Widget(name="a", owner_id="o"))
    with pytest.raises(ConditionFailed) as conflict:
        widgets.create(Widget(id=widget.id, name="b", owner_id="o"))
    assert conflict.value.key == {"id": widget.id}
    with pytest.raises(ItemNotFound) as missing_update:
        widgets.update("nope", note="x")
    assert missing_update.value.key == {"id": "nope"}
    with pytest.raises(ItemNotFound) as missing_delete:
        widgets.delete("nope", must_exist=True)
    assert missing_delete.value.key == {"id": "nope"}


def test_update_action_on_a_missing_item_cancels(widgets: DynamoRepository[Widget]) -> None:
    """A transaction Update needs its item to exist, and SET and REMOVE land together when it does."""
    with pytest.raises(TransactionCanceled) as excinfo:
        transact_write([widgets.update_action("nope", name="x")])
    assert excinfo.value.conditional_check_failed

    widget = widgets.create(Widget(name="a", owner_id="o", note="hi"))
    transact_write([widgets.update_action(widget.id, name="Renamed", note=None)])
    stored = widgets.get_or_raise(widget.id)
    assert (stored.name, stored.note) == ("Renamed", None)
    assert widgets.query("name_lower-index", "renamed").items == [stored]


def test_put_with_condition(widgets: DynamoRepository[Widget]) -> None:
    """A put carrying a condition fails when the condition does not hold."""
    widget = widgets.create(Widget(name="a", owner_id="o", score=1))
    with pytest.raises(ConditionFailed):
        widgets.put(widget, condition=Attr("score").eq(99))
    widgets.put(widget.model_copy(update={"score": 2}), condition=Attr("score").eq(1))
    assert widgets.get_or_raise(widget.id).score == 2


def test_gsi_query_with_range_condition_and_pagination(widgets: DynamoRepository[Widget]) -> None:
    """An index query honours the range condition and pages through results."""
    mine = make_widgets("me", 7)
    widgets.batch_put(mine + make_widgets("other", 3))

    seen: list[Widget] = []
    cursor: str | None = None
    pages = 0
    while True:
        page = widgets.query("owner_id-created_at-index", "me", limit=3, cursor=cursor)
        pages += 1
        seen.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            break
    assert pages == 3
    assert [w.name for w in seen] == [w.name for w in mine]

    newest_first = widgets.query("owner_id-created_at-index", "me", scan_forward=False, limit=2)
    assert [w.name for w in newest_first.items] == ["w6", "w5"]

    since = mine[4].created_at
    recent = widgets.query("owner_id-created_at-index", "me", range_condition=RangeCondition.gte(since))
    assert [w.name for w in recent.items] == ["w4", "w5", "w6"]

    window = widgets.query(
        "owner_id-created_at-index",
        "me",
        range_condition=RangeCondition.between(mine[1].created_at, mine[3].created_at),
    )
    assert [w.name for w in window.items] == ["w1", "w2", "w3"]

    assert len(widgets.query_all("owner_id-created_at-index", "me", page_size=2, reason="completeness-check")) == 7
    filtered = widgets.query("owner_id-created_at-index", "me", filter_expression=Attr("score").gt(4))
    assert [w.name for w in filtered.items] == ["w5", "w6"]


def test_query_all_follows_pages_a_filter_left_empty(widgets: DynamoRepository[Widget]) -> None:
    """A filtered walk keeps paging past empty pages and honours the range condition and order."""
    mine = make_widgets("me", 9)
    widgets.batch_put(mine)

    high = widgets.query_all(
        "owner_id-created_at-index",
        "me",
        filter_expression=Attr("score").gte(7),
        page_size=2,
        scan_forward=False,
        reason="completeness-check",
    )
    assert [w.name for w in high] == ["w8", "w7"]

    since = widgets.query_all(
        "owner_id-created_at-index",
        "me",
        range_condition=RangeCondition.gte(mine[6].created_at),
        reason="completeness-check",
    )
    assert [w.name for w in since] == ["w6", "w7", "w8"]

    with pytest.raises(ValueError, match="widgets index 'name_lower\\-index' has no"):
        widgets.query_all("name_lower-index", "x", range_condition=RangeCondition.eq("y"), reason="completeness-check")


@pytest.mark.parametrize("reason", ["", "because", "first-page"])
def test_a_full_read_without_a_known_reason_is_refused(widgets: DynamoRepository[Widget], reason: Any) -> None:
    """Reading every page needs a named full-fetch reason, so an unknown one fails before any page is read."""
    widgets.batch_put(make_widgets("me", 3))

    with pytest.raises(ValueError, match="reason"):
        widgets.query_all("owner_id-created_at-index", "me", reason=reason)
    with pytest.raises(ValueError, match="reason"):
        widgets.scan_all(reason=reason)


def test_scan_all_follows_pages_a_filter_left_empty(widgets: DynamoRepository[Widget]) -> None:
    """A filtered scan keeps paging past empty pages, with or without a page size."""
    widgets.batch_put(make_widgets("me", 12))

    assert sorted(
        w.name
        for w in widgets.scan_all(filter_expression=Attr("score").gt(9), page_size=2, reason="completeness-check")
    ) == [
        "w10",
        "w11",
    ]
    assert len(widgets.scan_all(filter_expression=Attr("owner_id").eq("me"), reason="completeness-check")) == 12


def test_count_query_counts_matches_on_an_index_and_the_table(dynamo_tables: Any) -> None:
    """The count covers every match of the hash key and nothing outside it."""
    part_cars = DynamoRepository(PartCar, PART_CARS)
    part_cars.batch_put(
        [PartCar(part_id="p1", car_id=f"c{i}") for i in range(4)] + [PartCar(part_id="p2", car_id="c0")]
    )

    assert part_cars.count_query(None, "p1") == 4
    assert part_cars.count_query("car_id-part_id-index", "c0") == 2
    assert part_cars.count_query(None, "missing") == 0


def test_query_range_condition_requires_range_key(widgets: DynamoRepository[Widget]) -> None:
    """A range condition on an index with no range key is refused."""
    with pytest.raises(ValueError, match="widgets index 'name_lower\\-index' has no"):
        widgets.query("name_lower-index", "x", range_condition=RangeCondition.eq("y"))
    with pytest.raises(KeyError):
        widgets.query("missing-index", "x")


def test_cursor_round_trip_and_rejection() -> None:
    """A cursor round trips and a tampered one is rejected."""
    key = {"id": "abc", "sort_order": 3}
    assert decode_cursor(encode_cursor(key)) == key
    assert encode_cursor(None) is None
    assert decode_cursor(None) is None
    with pytest.raises(ValueError, match="The pagination cursor is not valid\\."):
        decode_cursor("not-base64-json")


def test_cursor_keeps_key_types_and_refuses_a_scoped_token() -> None:
    """A fractional number and a binary key survive the round trip, and a scoped token is refused."""
    key = {"id": b"\x00\x01", "score": Decimal("1.10")}
    decoded = decode_cursor(encode_cursor(key))
    assert decoded == key
    assert decoded is not None
    assert str(decoded["score"]) == "1.10"
    with pytest.raises(ValueError, match="The pagination cursor is not valid\\."):
        decode_cursor(encode_start_key({"id": "abc"}, scope="another-listing"))


def test_base_table_query_on_composite_key(dynamo_tables: Any) -> None:
    """The base table can be queried by partition key on a composite key table."""
    part_cars = DynamoRepository(PartCar, PART_CARS)
    part_cars.batch_put(
        [PartCar(part_id="p1", car_id=f"c{i}") for i in range(3)] + [PartCar(part_id="p2", car_id="c0")]
    )

    assert [row.car_id for row in part_cars.query(None, "p1").items] == ["c0", "c1", "c2"]
    assert [row.part_id for row in part_cars.query("car_id-part_id-index", "c0").items] == ["p1", "p2"]
    assert part_cars.get("p1", "c1") is not None
    with pytest.raises(ValueError, match="part_cars requires a sort key value"):
        part_cars.get("p1")
    part_cars.delete("p1", "c1")
    fetched = part_cars.batch_get([("p1", "c0"), ("p1", "c1"), {"part_id": "p2", "car_id": "c0"}])
    assert [(row.part_id, row.car_id) for row in fetched] == [("p1", "c0"), ("p2", "c0")]


def test_batch_operations_above_chunk_size(widgets: DynamoRepository[Widget]) -> None:
    """Batch writes and reads work beyond one chunk."""
    models = make_widgets("bulk", 60)
    widgets.batch_put(models)
    ids = [w.id for w in models]

    fetched = widgets.batch_get(ids)
    assert {w.id for w in fetched} == set(ids)
    assert len(widgets.scan_all(page_size=7, reason="completeness-check")) == 60

    widgets.batch_delete(ids)
    assert widgets.scan_all(reason="completeness-check") == []


def test_scan_excludes_unique_lookup_items(widgets: DynamoRepository[Widget]) -> None:
    """A scan skips the unique lookup sentinel rows."""
    widgets.create(Widget(name="a", owner_id="o", score=1))
    widgets.create(Widget(name="b", owner_id="o", score=2))
    widgets.ensure_unique("name", "a")
    page = widgets.scan()
    assert sorted(w.name for w in page.items) == ["a", "b"]
    only_high = widgets.scan(filter_expression=Attr("score").gt(1))
    assert [w.name for w in only_high.items] == ["b"]


def test_ensure_and_release_unique(users: DynamoRepository[User]) -> None:
    """A unique lookup can be claimed and released."""
    users.ensure_unique("email", "a@b.c", owner_id="u1")
    assert users.is_unique_taken("email", "a@b.c")
    with pytest.raises(ConditionFailed):
        users.ensure_unique("email", "a@b.c", owner_id="u2")
    users.release_unique("email", "a@b.c")
    assert not users.is_unique_taken("email", "a@b.c")
    users.ensure_unique("email", "a@b.c", owner_id="u2")


def test_unique_lookup_rejected_on_composite_table(dynamo_tables: Any) -> None:
    """Unique lookups are refused on a composite key table."""
    part_cars = DynamoRepository(PartCar, PART_CARS)
    with pytest.raises(ValueError, match="part_cars has a composite key; unique"):
        part_cars.ensure_unique("car_id", "x")


def test_transact_write_enforces_uniqueness(users: DynamoRepository[User]) -> None:
    """A transactional write enforces the unique lookup and rolls back on conflict."""
    first = User(username="Tyler", email="T@example.com")
    transact_write(
        [
            users.create_action(first),
            users.ensure_unique_action("username", "tyler", owner_id=first.id),
            users.ensure_unique_action("email", "t@example.com", owner_id=first.id),
        ]
    )
    assert users.get_or_raise(first.id).username == "Tyler"
    assert users.query("username_lower-index", "tyler").items == [first]

    second = User(username="tyler", email="other@example.com")
    with pytest.raises(TransactionCanceled) as excinfo:
        transact_write(
            [
                users.create_action(second),
                users.ensure_unique_action("username", "tyler", owner_id=second.id),
                users.ensure_unique_action("email", "other@example.com", owner_id=second.id),
            ]
        )
    assert excinfo.value.conditional_check_failed
    assert users.get(second.id) is None
    assert not users.is_unique_taken("email", "other@example.com")

    transact_write(
        [
            users.update_action(first.id, username="Tyler2"),
            users.release_unique_action("username", "tyler"),
            users.ensure_unique_action("username", "tyler2", owner_id=first.id),
        ]
    )
    assert users.get_or_raise(first.id).username == "Tyler2"
    assert users.query("username_lower-index", "tyler2").items[0].id == first.id
    assert not users.is_unique_taken("username", "tyler")

    transact_write(
        [
            users.delete_action(first.id, must_exist=True),
            users.release_unique_action("username", "tyler2"),
            users.condition_check_action(users.unique_lookup_item("email", "t@example.com")["id"]),
        ]
    )
    assert users.get(first.id) is None
    assert not users.is_unique_taken("username", "tyler2")


def test_transact_write_condition_check_failure(users: DynamoRepository[User]) -> None:
    """A failed condition check cancels the whole transaction."""
    with pytest.raises(TransactionCanceled):
        transact_write([users.condition_check_action("missing"), users.create_action(User(username="a", email="b"))])
    assert users.scan_all(reason="completeness-check") == []


def test_transact_write_limits() -> None:
    """A transaction beyond the item limit is refused."""
    transact_write([])
    with pytest.raises(ValueError, match="transact_write accepts at most 100"):
        transact_write([{"Put": {}}] * 101)


def test_derived_attributes_survive_update(dynamo_tables: Any) -> None:
    """Lowercase mirrors are recomputed on update."""
    votes = DynamoRepository(Vote, VOTES)
    entity_id = str(uuid4())
    vote = votes.create(Vote(user_id="u1", entity_type="part", entity_id=entity_id, vote_type="upvote"))
    votes.update(vote.id, vote_type="downvote")
    found = votes.query("entity_key-user_id-index", f"part#{entity_id}", range_condition=RangeCondition.eq("u1"))
    assert [v.vote_type for v in found.items] == ["downvote"]
