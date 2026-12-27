"""Decode DynamoDB Streams records into plain Python values.

Every stream consumer reads its record through `stream_images`, so each attribute
type arrives the way a boto3 resource read of the same item would return it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from webbpulse.events import deserialize_image

if TYPE_CHECKING:
    from collections.abc import Mapping


def stream_images(record: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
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
