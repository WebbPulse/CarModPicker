"""In-memory matching and sortable key helpers for search over scanned DynamoDB tables."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TypeVar

from app.common.api.schemas.pagination import CursorPage
from app.common.api.utils.cursor_pagination import paginate_in_memory
from app.common.core.config import settings
from app.common.db.dynamo.models import DynamoModel
from app.common.db.dynamo.repository import DynamoRepository
from app.common.db.dynamo.serialization import encode_datetime

FIRST_PRINTABLE_ASCII: int = 0x20
LAST_PRINTABLE_ASCII: int = 0x7E

TModel = TypeVar("TModel", bound=DynamoModel)
U = TypeVar("U")

NUMERIC_WIDTH = 15
NUMERIC_MAX = 10**NUMERIC_WIDTH - 1


def normalize_term(term: str | None) -> str:
    """Lowercase and trim a search term, mapping None to the empty string."""
    return (term or "").strip().lower()


def contains(term: str, *values: object) -> bool:
    """True when any value contains `term`. An empty term matches everything."""
    if not term:
        return True
    return any(value is not None and term in str(value).lower() for value in values)


def starts_with(term: str, *values: object) -> bool:
    """True when any value starts with `term`. An empty term matches everything."""
    if not term:
        return True
    return any(value is not None and str(value).lower().startswith(term) for value in values)


@dataclass(frozen=True)
class Matches[TModel: DynamoModel]:
    """Items that matched a search, and whether the search stopped before the end of its table.

    Attributes:
        items: The matches found.
        truncated: Whether unread items may hold more matches.
    """

    items: list[TModel]
    truncated: bool = False


def scan_matching[TModel: DynamoModel](
    repository: DynamoRepository[TModel],
    predicate: Callable[[TModel], bool],
    *,
    page_limit: int | None = None,
    page_size: int | None = None,
) -> Matches[TModel]:
    """Items matching `predicate`, scanning at most a bounded number of pages.

    The page limit keeps an unindexed search from scanning a whole table; results
    are therefore best effort rather than exhaustive.

    Args:
        repository: The table to scan.
        predicate: Reports whether an item matches.
        page_limit: The most scan pages to read, the configured limit when None.
        page_size: The most items to read per scan page.

    Returns:
        The matches, marked truncated when the page limit ended the scan.
    """
    max_pages = page_limit if page_limit is not None else settings.DYNAMODB_SEARCH_SCAN_PAGE_LIMIT
    matched: list[TModel] = []
    cursor: str | None = None
    for _ in range(max_pages):
        page = repository.scan(limit=page_size, cursor=cursor)
        matched.extend(item for item in page.items if predicate(item))
        cursor = page.next_cursor
        if cursor is None:
            break
    return Matches(items=matched, truncated=cursor is not None)


def _invert_ascii(value: str) -> str:
    """Reverse the order of printable ASCII so a sort ascending reads as descending."""
    return "".join(
        chr(LAST_PRINTABLE_ASCII - (ord(char) - FIRST_PRINTABLE_ASCII))
        if FIRST_PRINTABLE_ASCII <= ord(char) <= LAST_PRINTABLE_ASCII
        else char
        for char in value
    )


def text_key(value: object, *, descending: bool = False, missing_last: bool = True) -> str:
    """A sortable key for text, with missing values ordered first or last."""
    if value is None or value == "":
        return "~" if missing_last else " "
    text = str(value).lower()
    return _invert_ascii(text) if descending else text


def numeric_key(value: float | None, *, descending: bool = False, missing_last: bool = True) -> str:
    """A zero padded sortable key for a number, clamped to the supported width."""
    if value is None:
        return "~" if missing_last else " "
    clamped = max(0, min(int(value), NUMERIC_MAX))
    if descending:
        clamped = NUMERIC_MAX - clamped
    return f"{clamped:0{NUMERIC_WIDTH}d}"


def datetime_key(value: datetime | None, *, descending: bool = False) -> str:
    """A sortable key for a timestamp, with missing values ordered last."""
    if value is None:
        return "~"
    encoded = encode_datetime(value)
    return _invert_ascii(encoded) if descending else encoded


def compound_key(*keys: str) -> str:
    """Join sort keys into one, separated by a character no key contains."""
    return "\x1f".join(keys)


def paginate[TModel: DynamoModel, U](
    items: Iterable[TModel],
    *,
    limit: int,
    cursor: str | None,
    sort_key: Callable[[TModel], str],
    transform: Callable[[TModel], U],
    truncated: bool = False,
) -> CursorPage[U]:
    """Sort, page and transform items in memory into a cursor page.

    Args:
        items: Every loaded item of the list.
        limit: The page size.
        cursor: The cursor the request sent, None for the first page.
        sort_key: The key the list is ordered by.
        transform: Turns an item into its read shape.
        truncated: Whether the source stopped reading before its end.

    Returns:
        The page, with a total on the first page.
    """
    return paginate_in_memory(
        items,
        limit=limit,
        cursor=cursor,
        sort_key=sort_key,
        item_id=lambda item: str(item.id),
        transform=transform,
        truncated=truncated,
    )
