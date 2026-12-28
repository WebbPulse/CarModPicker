"""The post-deploy suite's polling helper waits out index lag and never hides a failure."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

HELPER = Path(__file__).resolve().parents[2] / "e2e" / "eventual_reads.py"


class FakeClock:
    """A monotonic clock that only `sleep` advances."""

    def __init__(self) -> None:
        """Start at zero with no sleeps recorded."""
        self.now: float = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        """The current fake time."""
        return self.now

    def sleep(self, seconds: float) -> None:
        """Record the pause and move time past it."""
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture(scope="module")
def helper() -> ModuleType:
    """The polling helper, loaded by path because `e2e` is not a package."""
    spec = importlib.util.spec_from_file_location("eventual_reads", HELPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def clock(helper: ModuleType, monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    """A fake clock in place of the helper's `time` module."""
    fake = FakeClock()
    monkeypatch.setattr(helper, "time", fake)
    return fake


def test_a_settled_first_result_returns_without_waiting(helper: ModuleType, clock: FakeClock) -> None:
    """A read that already shows the write costs one attempt and no pause."""
    assert helper.eventually(lambda: ["alert"], lambda rows: "alert" in rows) == ["alert"]
    assert clock.sleeps == []


def test_a_lagging_read_is_repeated_until_it_settles(helper: ModuleType, clock: FakeClock) -> None:
    """An index that misses the write twice is read a third time."""
    answers: list[list[str]] = [[], [], ["alert"]]
    result = helper.eventually(lambda: answers.pop(0), lambda rows: "alert" in rows, interval_seconds=0.5)
    assert result == ["alert"]
    assert clock.sleeps == [0.5, 0.5]


def test_a_read_that_never_settles_returns_its_last_result_at_the_deadline(
    helper: ModuleType, clock: FakeClock
) -> None:
    """A write that never shows is handed back to the caller's assertion, within the deadline."""
    attempts: list[int] = []

    def attempt() -> int:
        """Count the attempts, answering the latest one."""
        attempts.append(len(attempts) + 1)
        return attempts[-1]

    result = helper.eventually(attempt, lambda _: False, deadline_seconds=2.0, interval_seconds=0.5)
    assert result == len(attempts) == 5
    assert clock.now == 2.0
