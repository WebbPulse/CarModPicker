"""Opaque cursor pagination helpers shared by the list endpoints."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Annotated, Any, TypeVar

from fastapi import Depends, Query
from webbpulse.dynamodb import InvalidStartKey, decode_start_key, encode_start_key
from webbpulse.listing import ListTotal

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


def page_from_repository[TModel: DynamoModel, U](
    page: Page[TModel], transform: Callable[[TModel], U], *, request_cursor: str | None
) -> CursorPage[U]:
    """Convert a repository page into the API's cursor page shape.

    The total is what the first page alone proves: exact when nothing follows it, a lower
    bound otherwise.

    Args:
        page: The repository page.
        transform: Turns a stored item into its read shape.
        request_cursor: The cursor the request sent, None for the first page.

    Returns:
        The page.
    """
    return CursorPage.build(
        [transform(item) for item in page.items],
        request_cursor=request_cursor,
        next_cursor=page.next_cursor,
        total=lambda: ListTotal.from_loaded(len(page.items), has_more=page.next_cursor is not None),
    )


def paginate_in_memory[T, U](
    items: Iterable[T],
    *,
    limit: int,
    cursor: str | None,
    sort_key: Callable[[T], str],
    item_id: Callable[[T], str],
    transform: Callable[[T], U],
    truncated: bool = False,
) -> CursorPage[U]:
    """Sort, slice and cursor a loaded collection.

    Args:
        items: Every loaded item of the list.
        limit: The page size.
        cursor: The cursor the request sent, None for the first page.
        sort_key: The key the list is ordered by.
        item_id: The tie breaker between equal sort keys.
        transform: Turns an item into its read shape.
        truncated: Whether the source stopped reading before its end, which makes the
            total a lower bound.

    Returns:
        The page, with the collection's size as the total on the first page.
    """
    ordered = sorted(items, key=lambda item: (sort_key(item), item_id(item)))
    total = ListTotal(count=len(ordered), is_lower_bound=truncated)
    position = decode_position(cursor)
    if position is not None:
        after = (str(position.get("k", "")), str(position.get("id", "")))
        ordered = [item for item in ordered if (sort_key(item), item_id(item)) > after]
    window = ordered[:limit]
    next_cursor = None
    if len(ordered) > limit:
        last = window[-1]
        next_cursor = encode_position({"k": sort_key(last), "id": item_id(last)})
    return CursorPage.build(
        [transform(item) for item in window],
        request_cursor=cursor,
        next_cursor=next_cursor,
        total=lambda: total,
    )
