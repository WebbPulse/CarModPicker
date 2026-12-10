"""Decode DynamoDB Streams records into plain Python values.

Every stream consumer reads its record through `stream_images`, so each attribute
type arrives the way a boto3 resource read of the same item would return it, and
names a failed record through `stream_sequence_number`.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

from webbpulse.events import deserialize_image


def stream_images(record: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Decode the new and old images of one stream record.

    Args:
        record: One DynamoDB Streams record in the low level wire shape an event
            source mapping delivers.

    Returns:
        `(new_image, old_image)`, each decoded with botocore's `TypeDeserializer`:
        numbers as `Decimal`, binary as `Binary`, sets as `set`, maps and lists
        recursively. An image the record does not carry is `{}`.
    """
    return deserialize_image(record, "NewImage"), deserialize_image(record, "OldImage")


def stream_sequence_number(record: Mapping[str, Any]) -> Optional[str]:
    """The sequence number a failed stream record is reported under.

    A DynamoDB Streams event source mapping matches each `batchItemFailures`
    `itemIdentifier` against the record's `dynamodb.SequenceNumber`, not its
    `eventID`, and checkpoints at the lowest one reported. A top-level
    `sequenceNumber` wins when a record carries one.

    Args:
        record: One DynamoDB Streams record.

    Returns:
        The sequence number as a string, or `None` when the record carries none,
        in which case there is nothing it can be reported under.
    """
    sequence_number = record.get("sequenceNumber")
    if sequence_number is None:
        section = record.get("dynamodb")
        if isinstance(section, Mapping):
            sequence_number = section.get("SequenceNumber")
    if sequence_number is None:
        return None
    return str(sequence_number)
