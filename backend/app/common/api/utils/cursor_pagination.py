"""Opaque cursor pagination helpers shared by the list endpoints."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Annotated, Any, TypeVar

from fastapi import Depends, Query
from webbpulse.dynamodb import InvalidStartKey, decode_start_key, encode_start_key

from app.common.api.schemas.pagination import CursorPage
from app.common.api.utils.response_patterns import ResponsePatterns
from app.common.db.dynamo.models import DynamoModel
from app.common.db.dynamo.repository import Page

T = TypeVar("T")
U = TypeVar("U")
TModel = TypeVar("TModel", bound=DynamoModel)

MAX_PAGE_SIZE = 1000
DEFAULT_PAGE_SIZE = 100
POSITION_CURSOR_SCOPE = "in-memory-position"


@dataclass(frozen=True)
class CursorParams:
    """The limit and cursor a list request was called with."""

    limit: int
    cursor: str | None


def get_cursor_params(
    limit: Annotated[
        int, Query(ge=1, le=MAX_PAGE_SIZE, description="Maximum number of items to return")
    ] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(description="Opaque cursor from a previous page's next_cursor")] = None,
) -> CursorParams:
    """FastAPI dependency supplying validated pagination parameters."""
    return CursorParams(limit=limit, cursor=cursor)


CursorParamsDep = Annotated[CursorParams, Depends(get_cursor_params)]


def encode_position(position: dict[str, str]) -> str:
    """Encode an in-memory sort position as an opaque cursor scoped to `POSITION_CURSOR_SCOPE`.

    Args:
        position: The sort key and id of the last item on the page.

    Returns:
        The cursor.

    Raises:
        ValueError: The position is empty, which has no next page to point at.
    """
    cursor = encode_start_key(position, scope=POSITION_CURSOR_SCOPE)
    if cursor is None:
        msg = "a pagination position needs at least one attribute"
        raise ValueError(msg)
    return cursor


def decode_position(cursor: str | None) -> dict[str, Any] | None:
    """Decode a cursor from `encode_position`, raising 400 when it is malformed.

    Args:
        cursor: The client-supplied cursor, None or empty for the first page.

    Returns:
        The sort position, or None for the first page.

    Raises:
        HTTPException: 400 when the cursor is malformed or was minted under another scope,
            such as a repository start key.
    """
    try:
        return decode_start_key(cursor, scope=POSITION_CURSOR_SCOPE)
    except InvalidStartKey:
        ResponsePatterns.raise_bad_request("Invalid pagination cursor")


def page_from_repository[TModel: DynamoModel, U](page: Page[TModel], transform: Callable[[TModel], U]) -> CursorPage[U]:
    """Convert a repository page into the API's cursor page shape."""
    return CursorPage(
        items=[transform(item) for item in page.items],
        next_cursor=page.next_cursor,
        has_next=page.next_cursor is not None,
    )


def paginate_in_memory[T, U](
    items: Iterable[T],
    *,
    limit: int,
    cursor: str | None,
    sort_key: Callable[[T], str],
    item_id: Callable[[T], str],
    transform: Callable[[T], U],
) -> CursorPage[U]:
    """Sort, slice and cursor a fully loaded collection."""
    ordered = sorted(items, key=lambda item: (sort_key(item), item_id(item)))
    position = decode_position(cursor)
    if position is not None:
        after = (str(position.get("k", "")), str(position.get("id", "")))
        ordered = [item for item in ordered if (sort_key(item), item_id(item)) > after]
    window = ordered[:limit]
    has_next = len(ordered) > limit
    next_cursor = None
    if has_next:
        last = window[-1]
        next_cursor = encode_position({"k": sort_key(last), "id": item_id(last)})
    return CursorPage(items=[transform(item) for item in window], next_cursor=next_cursor, has_next=has_next)
