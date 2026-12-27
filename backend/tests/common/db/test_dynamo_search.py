"""Covers the shared DynamoDB search helpers: matching, scanning, cursor paging and sort keys."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.common.core.config import settings
from app.common.db.dynamo import search
from app.common.db.dynamo.models import TimestampedDynamoModel
from app.common.db.dynamo.repository import DynamoRepository
from app.common.db.dynamo.tables import CarTableSpec, gsi

GADGETS = CarTableSpec(
    logical_name="gadgets",
    gsis=(gsi("owner_id", "created_at"),),
    lowercase_mirrors=(("name", "name_lower"),),
)


class Gadget(TimestampedDynamoModel):
    """A throwaway model used to exercise the search helpers."""

    name: str
    owner_id: str
    price_cents: int | None = None
    note: str | None = None


@pytest.fixture
def gadgets(dynamo_tables: Any) -> DynamoRepository[Gadget]:
    """A repository of 300 gadgets spread across families, owners, prices and timestamps."""
    dynamo_tables.create_table(**GADGETS.create_table_request(settings.dynamodb_table_prefix))
    repo = DynamoRepository(Gadget, GADGETS)
    base = datetime(2024, 1, 1, tzinfo=UTC)
    items = []
    for index in range(300):
        family = "Turbo" if index % 3 == 0 else ("Brake" if index % 3 == 1 else "Exhaust")
        items.append(
            Gadget(
                name=f"{family} Kit {index:03d}",
                owner_id=f"owner-{index % 7}",
                price_cents=None if index % 25 == 0 else (index * 37) % 5000,
                note="stage two upgrade" if index % 10 == 0 else None,
                created_at=base + timedelta(minutes=index),
                updated_at=base + timedelta(minutes=index),
            )
        )
    repo.batch_put(items)
    return repo


def _collect(repo: DynamoRepository[Gadget], matched: list[Gadget], sort_key, limit: int) -> list[Gadget]:
    """Walk every page of a cursor paginated result and return the items in order."""
    seen: list[Gadget] = []
    cursor = None
    while True:
        page = search.paginate(matched, limit=limit, cursor=cursor, sort_key=sort_key, transform=lambda g: g)
        seen.extend(page.items)
        assert len(page.items) <= limit
        if not page.has_next:
            assert page.next_cursor is None
            return seen
        assert page.next_cursor is not None
        cursor = page.next_cursor


def test_contains_is_case_insensitive_substring(gadgets: DynamoRepository[Gadget]) -> None:
    """contains matches a substring regardless of case, after term normalisation."""
    term = search.normalize_term("  tURBO ")
    matched = search.scan_matching(gadgets, lambda g: search.contains(term, g.name, g.note)).items
    assert len(matched) == 100
    assert all("Turbo" in g.name for g in matched)


def test_contains_matches_across_fields(gadgets: DynamoRepository[Gadget]) -> None:
    """contains searches every field it is given, not just the first."""
    term = search.normalize_term("STAGE TWO")
    matched = search.scan_matching(gadgets, lambda g: search.contains(term, g.name, g.note)).items
    assert len(matched) == 30
    assert all(g.note == "stage two upgrade" for g in matched)


def test_starts_with_and_empty_term(gadgets: DynamoRepository[Gadget]) -> None:
    """starts_with anchors at the front, and an empty term matches everything."""
    matched = search.scan_matching(gadgets, lambda g: search.starts_with("brake", g.name)).items
    assert len(matched) == 100
    assert search.contains("", None) is True
    assert search.starts_with("", None) is True
    assert search.contains("kit", None) is False


def test_scan_page_limit_caps_pages_read(gadgets: DynamoRepository[Gadget]) -> None:
    """page_limit bounds how many scan pages are read."""
    partial = search.scan_matching(gadgets, lambda g: True, page_limit=2, page_size=40).items
    assert len(partial) == 80
    full = search.scan_matching(gadgets, lambda g: True, page_limit=100, page_size=40).items
    assert len(full) == 300


def test_scan_reports_whether_the_page_limit_cut_it_short(gadgets: DynamoRepository[Gadget]) -> None:
    """A scan stopped by its page limit is truncated, and one that read the whole table is not."""
    assert search.scan_matching(gadgets, lambda g: True, page_limit=2, page_size=40).truncated is True
    assert search.scan_matching(gadgets, lambda g: True, page_limit=100, page_size=40).truncated is False


def test_paginate_total_is_a_lower_bound_only_for_a_truncated_scan(gadgets: DynamoRepository[Gadget]) -> None:
    """The first page counts every match, as a floor when the scan stopped early."""
    totals = []
    for page_limit in (2, 100):
        matches = search.scan_matching(gadgets, lambda g: True, page_limit=page_limit, page_size=40)
        page = search.paginate(
            matches.items,
            limit=10,
            cursor=None,
            sort_key=lambda g: search.text_key(g.name),
            transform=lambda g: g,
            truncated=matches.truncated,
        )
        totals.append((page.total, page.total_is_lower_bound))
    assert totals == [(80, True), (300, False)]


def test_cursor_walk_is_complete_and_ordered_by_name(gadgets: DynamoRepository[Gadget]) -> None:
    """A full cursor walk returns every item once, ordered case insensitively by name."""
    matched = search.scan_matching(gadgets, lambda g: True, page_size=50).items
    walked = _collect(gadgets, matched, lambda g: search.text_key(g.name), limit=17)
    assert len(walked) == 300
    assert len({g.id for g in walked}) == 300
    names = [g.name for g in walked]
    assert names == sorted(names, key=str.lower)


def test_numeric_sort_ascending_puts_missing_last(gadgets: DynamoRepository[Gadget]) -> None:
    """Ascending numeric sort orders present values first and missing ones last."""
    matched = search.scan_matching(gadgets, lambda g: True).items
    walked = _collect(gadgets, matched, lambda g: search.numeric_key(g.price_cents), limit=64)
    prices = [g.price_cents for g in walked]
    present = [p for p in prices if p is not None]
    assert present == sorted(present)
    assert prices[-12:] == [None] * 12


def test_numeric_sort_descending(gadgets: DynamoRepository[Gadget]) -> None:
    """Descending numeric sort reverses the order and omits rows with no price."""
    matched = search.scan_matching(gadgets, lambda g: g.price_cents is not None).items
    walked = _collect(gadgets, matched, lambda g: search.numeric_key(g.price_cents, descending=True), limit=50)
    prices = [g.price_cents for g in walked]
    assert prices == sorted(prices, reverse=True)  # type: ignore[type-var]
    assert len(prices) == 288


def test_datetime_sort_descending(gadgets: DynamoRepository[Gadget]) -> None:
    """Datetime sort orders both directions correctly."""
    matched = search.scan_matching(gadgets, lambda g: True).items
    walked = _collect(gadgets, matched, lambda g: search.datetime_key(g.created_at, descending=True), limit=99)
    stamps = [g.created_at for g in walked]
    assert stamps == sorted(stamps, reverse=True)
    ascending = _collect(gadgets, matched, lambda g: search.datetime_key(g.created_at), limit=99)
    assert [g.created_at for g in ascending] == sorted(stamps)


def test_compound_key_orders_by_primary_then_secondary(gadgets: DynamoRepository[Gadget]) -> None:
    """A compound key orders by the primary key then the secondary one."""
    matched = search.scan_matching(gadgets, lambda g: True).items
    walked = _collect(
        gadgets,
        matched,
        lambda g: search.compound_key(search.text_key(g.owner_id), search.datetime_key(g.created_at, descending=True)),
        limit=41,
    )
    pairs = [(g.owner_id, g.created_at) for g in walked]
    assert pairs == sorted(pairs, key=lambda pair: (pair[0], -pair[1].timestamp()))
