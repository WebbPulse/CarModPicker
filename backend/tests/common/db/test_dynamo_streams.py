"""Covers `stream_images` and `stream_sequence_number`, which every DynamoDB stream consumer reads through."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict

import pytest
from boto3.dynamodb.types import Binary

from app.common.db.dynamo.streams import stream_images, stream_sequence_number


def record_with(new_image: Dict[str, Any] | None, old_image: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Build one stream record in the low level wire shape an event source mapping delivers.

    Args:
        new_image: The wire-format `NewImage`, or `None` to leave it out.
        old_image: The wire-format `OldImage`, or `None` to leave it out.

    Returns:
        The record.
    """
    dynamodb: Dict[str, Any] = {"Keys": {"id": {"S": "k"}}, "SequenceNumber": "1"}
    if new_image is not None:
        dynamodb["NewImage"] = new_image
    if old_image is not None:
        dynamodb["OldImage"] = old_image
    return {"eventID": "1", "eventName": "MODIFY", "dynamodb": dynamodb}


@pytest.mark.parametrize(
    ("wire", "expected"),
    [
        pytest.param({"S": "text"}, "text", id="S"),
        pytest.param({"N": "1999"}, Decimal("1999"), id="N"),
        pytest.param({"B": b"\x00\x01"}, Binary(b"\x00\x01"), id="B"),
        pytest.param({"BOOL": True}, True, id="BOOL"),
        pytest.param({"BOOL": False}, False, id="BOOL-false"),
        pytest.param({"NULL": True}, None, id="NULL"),
        pytest.param(
            {"M": {"make": {"S": "Mazda"}, "year": {"N": "1991"}, "tags": {"L": [{"S": "na"}]}}},
            {"make": "Mazda", "year": Decimal("1991"), "tags": ["na"]},
            id="M",
        ),
        pytest.param(
            {"L": [{"S": "a"}, {"N": "2"}, {"BOOL": True}, {"NULL": True}, {"M": {"k": {"S": "v"}}}]},
            ["a", Decimal("2"), True, None, {"k": "v"}],
            id="L",
        ),
        pytest.param({"SS": ["a", "b"]}, {"a", "b"}, id="SS"),
        pytest.param({"NS": ["1", "2.5"]}, {Decimal("1"), Decimal("2.5")}, id="NS"),
        pytest.param({"BS": [b"\x01", b"\x02"]}, {Binary(b"\x01"), Binary(b"\x02")}, id="BS"),
    ],
)
def test_every_attribute_type_is_decoded(wire: Dict[str, Any], expected: Any) -> None:
    """Each DynamoDB attribute type arrives as the value a boto3 resource read would return."""
    new_image, old_image = stream_images(record_with({"field": wire}, {"field": wire}))
    assert new_image == {"field": expected}
    assert old_image == {"field": expected}


def test_no_attribute_is_left_in_its_wire_shape() -> None:
    """A whole item with every type decodes without a single `{"<type>": ...}` wrapper left over."""
    item = {
        "id": {"S": "u-1"},
        "count": {"N": "3"},
        "blob": {"B": b"x"},
        "active": {"BOOL": True},
        "gone": {"NULL": True},
        "meta": {"M": {"a": {"N": "1"}}},
        "items": {"L": [{"S": "x"}]},
        "names": {"SS": ["n"]},
        "nums": {"NS": ["4"]},
        "blobs": {"BS": [b"y"]},
    }
    new_image, _ = stream_images(record_with(item))
    assert new_image == {
        "id": "u-1",
        "count": Decimal("3"),
        "blob": Binary(b"x"),
        "active": True,
        "gone": None,
        "meta": {"a": Decimal("1")},
        "items": ["x"],
        "names": {"n"},
        "nums": {Decimal("4")},
        "blobs": {Binary(b"y")},
    }


def test_a_remove_has_an_empty_new_image() -> None:
    """A REMOVE carries only `OldImage`; the missing image is `{}`, not an error."""
    new_image, old_image = stream_images(record_with(None, {"id": {"S": "u-1"}}))
    assert new_image == {}
    assert old_image == {"id": "u-1"}


def test_a_record_without_a_dynamodb_section_decodes_to_two_empty_images() -> None:
    """A record that is not a stream record at all is two empty images."""
    assert stream_images({"eventID": "1"}) == ({}, {})


def test_the_sequence_number_is_the_nested_one_lambda_sends() -> None:
    """A delivered record carries its sequence only under `dynamodb`, never as `eventID`."""
    record = {"eventID": "evt-1", "dynamodb": {"SequenceNumber": "4421584500000000017450439091"}}
    assert stream_sequence_number(record) == "4421584500000000017450439091"


def test_a_top_level_sequence_number_wins() -> None:
    """A top-level `sequenceNumber` is read before the nested one."""
    record = {"sequenceNumber": "7", "dynamodb": {"SequenceNumber": "8"}}
    assert stream_sequence_number(record) == "7"


@pytest.mark.parametrize("record", [{}, {"eventID": "evt-1"}, {"dynamodb": {}}, {"dynamodb": "not-a-map"}])
def test_a_record_without_a_sequence_number_has_none(record: Dict[str, Any]) -> None:
    """With no sequence number there is nothing to report a failure under."""
    assert stream_sequence_number(record) is None
