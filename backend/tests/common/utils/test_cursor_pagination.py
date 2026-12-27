"""Tests for the in-memory cursor pagination helpers and their scoped cursors."""

from dataclasses import dataclass

import pytest
from fastapi import HTTPException

from app.common.api.schemas.pagination import CursorPage
from app.common.api.utils.cursor_pagination import (
    decode_position,
    encode_position,
    page_from_repository,
    paginate_in_memory,
)
from app.common.db.dynamo.models import TimestampedDynamoModel
from app.common.db.dynamo.repository import Page, encode_cursor


@dataclass(frozen=True)
class Row:
    """A sortable row with an id."""

    name: str
    id: str


ROWS = [Row(name=f"n{index}", id=f"id{index}") for index in range(5)]


def _page(cursor: str | None) -> tuple[list[str], str | None]:
    """Paginate `ROWS` two at a time from `cursor`.

    Args:
        cursor: The cursor to resume from, None for the first page.

    Returns:
        The names on the page and the cursor for the next one.
    """
    page = paginate_in_memory(
        ROWS,
        limit=2,
        cursor=cursor,
        sort_key=lambda row: row.name,
        item_id=lambda row: row.id,
        transform=lambda row: row.name,
    )
    return page.items, page.next_cursor


def test_position_round_trips() -> None:
    """A position decodes to exactly what was encoded, and no cursor means the first page."""
    position = {"k": "Name", "id": "abc"}
    assert decode_position(encode_position(position)) == position
    assert decode_position(None) is None
    assert decode_position("") is None


def test_paginate_in_memory_walks_every_page() -> None:
    """Following next_cursor visits every row once, in order."""
    names, cursor = _page(None)
    seen = list(names)
    while cursor is not None:
        names, cursor = _page(cursor)
        seen.extend(names)
    assert seen == [row.name for row in ROWS]


@pytest.mark.parametrize("cursor", ["not-a-cursor", "e30", "%%%"])
def test_malformed_position_is_a_bad_request(cursor: str) -> None:
    """A malformed cursor is a 400, never an exception that escapes as a 500."""
    with pytest.raises(HTTPException) as caught:
        decode_position(cursor)
    assert caught.value.status_code == 400


def test_repository_cursor_is_refused_as_a_position() -> None:
    """A repository start-key cursor carries another scope, so it cannot resume an in-memory listing."""
    cursor = encode_cursor({"k": "Name", "id": "abc"})
    assert cursor is not None
    with pytest.raises(HTTPException) as caught:
        decode_position(cursor)
    assert caught.value.status_code == 400


def test_empty_position_is_refused() -> None:
    """An empty position has nothing to resume from and is refused at encode time."""
    with pytest.raises(ValueError, match="a pagination position needs at least"):
        encode_position({})


@pytest.mark.parametrize("truncated", [False, True])
def test_total_is_counted_on_the_first_page_only(truncated: bool) -> None:
    """The first page totals the whole collection, and a later page leaves the total out."""

    def page(cursor: str | None) -> CursorPage[str]:
        """Return the page of row names after `cursor`."""
        return paginate_in_memory(
            ROWS,
            limit=2,
            cursor=cursor,
            sort_key=lambda row: row.name,
            item_id=lambda row: row.id,
            transform=lambda row: row.name,
            truncated=truncated,
        )

    first = page(None)
    assert (first.total, first.total_is_lower_bound) == (5, truncated)
    second = page(first.next_cursor)
    assert (second.total, second.total_is_lower_bound) == (None, False)


@pytest.mark.parametrize(
    ("next_cursor", "request_cursor", "expected"),
    [(None, None, (1, False)), ("more", None, (1, True)), (None, "more", (None, False))],
)
def test_repository_page_totals_what_the_first_page_proves(
    next_cursor: str | None, request_cursor: str | None, expected: tuple[int | None, bool]
) -> None:
    """A repository page is exact when nothing follows it, and a floor when a cursor does."""
    stored = Page(items=[TimestampedDynamoModel()], next_cursor=next_cursor)
    page = page_from_repository(stored, lambda item: item.id, request_cursor=request_cursor)
    assert (page.total, page.total_is_lower_bound) == expected


def test_page_with_other_items_keeps_its_cursor_and_total() -> None:
    """Replacing a page's items leaves the cursor, the total and the wire `has_next` alone."""
    page = CursorPage[str](items=["a"], next_cursor="more", total=7, total_is_lower_bound=True)
    assert page.with_items([1]).model_dump() == {
        "items": [1],
        "next_cursor": "more",
        "total": 7,
        "total_is_lower_bound": True,
        "has_next": True,
    }
