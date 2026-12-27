"""Generic cursor paginated response envelope."""

from collections.abc import Callable
from typing import Self, TypeVar

from pydantic import computed_field
from webbpulse.listing import ListTotal, PagedResponse
from webbpulse.pagination import PageResult

T = TypeVar("T")


class CursorPage[T](PagedResponse[T]):
    """One page of items, the cursor for the next page, and the list's total on the first page.

    `has_next` repeats what `next_cursor` says. It stays on the wire only for web clients
    released before `next_cursor` alone marked the end of a list.
    """

    @computed_field
    @property
    def has_next(self) -> bool:
        """Whether another page exists."""
        return self.next_cursor is not None

    @classmethod
    def build(
        cls,
        items: list[T],
        *,
        request_cursor: str | None,
        next_cursor: str | None,
        total: Callable[[], ListTotal | None] | None,
    ) -> Self:
        """Build a page, counting the list only when the request asked for its first page.

        Args:
            items: The page's items.
            request_cursor: The cursor the request sent, None or empty for the first page.
            next_cursor: The cursor for the next page, None at the end of the list.
            total: Computes the list's total, or None when it is not known.

        Returns:
            The page, with a total on the first page alone.
        """
        return cls.from_result(
            PageResult(items=items, next_cursor=next_cursor), request_cursor=request_cursor or None, total=total
        )

    def with_items[U](self, items: list[U]) -> "CursorPage[U]":
        """Return this page's cursor and total around other items.

        Args:
            items: The items that replace this page's, one for each.

        Returns:
            The new page.
        """
        return CursorPage(
            items=items,
            next_cursor=self.next_cursor,
            total=self.total,
            total_is_lower_bound=self.total_is_lower_bound,
        )
