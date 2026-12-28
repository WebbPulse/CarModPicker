"""Bounded polling for reads the product serves from an eventually consistent source.

A DynamoDB global secondary index cannot be read consistently, so a list or tally served
from one may briefly miss the write that preceded it. A flow that asserts on such a read
polls it here with a short deadline instead of trusting the first answer.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable

DEADLINE_SECONDS: Final = 10.0
"""How long a read may lag its write before the flow treats the difference as a failure."""

INTERVAL_SECONDS: Final = 0.5
"""The pause between two attempts."""


def eventually[T](
    attempt: Callable[[], T],
    settled: Callable[[T], bool],
    *,
    deadline_seconds: float = DEADLINE_SECONDS,
    interval_seconds: float = INTERVAL_SECONDS,
) -> T:
    """Repeat a call until its result has settled or the deadline passes.

    The last result is returned either way, so the caller's own assertions still decide the
    outcome and report the real response when it never settled.

    Args:
        attempt: The call to repeat. It must be safe to repeat while its result is unsettled.
        settled: Whether a result needs no further attempt. An unexpected failure should
            count as settled, so it is reported at once rather than polled.
        deadline_seconds: How long to keep trying, measured from the first attempt.
        interval_seconds: The pause between two attempts.

    Returns:
        The first settled result, or the last one seen before the deadline.
    """
    deadline = time.monotonic() + deadline_seconds
    result = attempt()
    while not settled(result) and time.monotonic() < deadline:
        time.sleep(interval_seconds)
        result = attempt()
    return result
