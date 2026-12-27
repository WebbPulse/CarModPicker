"""Tests for the in-memory cursor pagination helpers and their scoped cursors."""

from dataclasses import dataclass

import pytest
from fastapi import HTTPException

from app.common.api.utils.cursor_pagination import decode_position, encode_position, paginate_in_memory
from app.common.db.dynamo.repository import encode_cursor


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
