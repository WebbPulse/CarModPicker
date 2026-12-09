"""Reshape the test files' stream records into exactly what Lambda delivers."""

from __future__ import annotations

from typing import Any, Dict


def as_delivered(record: Dict[str, Any], event_id: str) -> Dict[str, Any]:
    """The record as a DynamoDB Streams event source mapping really sends it.

    The builders in these tests set `eventID` and a top-level `sequenceNumber`
    to the sequence number, which hides a consumer that reports the wrong one.
    Lambda sends neither: the sequence lives only at `dynamodb.SequenceNumber`
    and `eventID` is an unrelated id, so a failure reported under `eventID`
    matches nothing and the mapping retries the whole batch.

    Args:
        record: A stream record from one of the test builders.
        event_id: An `eventID` distinct from the record's sequence number.

    Returns:
        A copy with the distinct `eventID` and no top-level `sequenceNumber`.
    """
    delivered = {key: value for key, value in record.items() if key != "sequenceNumber"}
    delivered["eventID"] = event_id
    return delivered
