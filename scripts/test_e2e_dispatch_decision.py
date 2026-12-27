"""Tests for the owner choice of the staging e2e dispatcher."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_dispatch_decision import DeployRun, decide, main

NAMES = ["Deploy Backend", "Frontend Deploy"]
SHA = "7317bf2" + "0" * 33
OTHER = "f2623f9" + "0" * 33


def run(
    name: str,
    run_id: int,
    finished: str,
    conclusion: str | None = "success",
    sha: str = SHA,
) -> DeployRun:
    """Build a workflow run record, still running when it has no conclusion."""
    return {
        "id": run_id,
        "name": name,
        "head_sha": sha,
        "status": "completed" if conclusion else "in_progress",
        "conclusion": conclusion,
        "updated_at": finished,
    }


def test_exactly_one_of_two_green_deploys_dispatches() -> None:
    """The CAR-175 case: both deploys wake the dispatcher, one dispatches."""
    runs = [
        run("Deploy Backend", 1, "2026-12-27T09:12:00Z"),
        run("Frontend Deploy", 2, "2026-12-27T09:11:00Z"),
    ]
    assert decide(runs, NAMES, SHA, 1).verdict == "dispatch"
    assert decide(runs, NAMES, SHA, 2).verdict == "yield"


def test_deploys_that_finish_together_still_have_one_owner() -> None:
    """The run id breaks a tie on the finish time."""
    runs = [
        run("Deploy Backend", 1, "2026-12-27T09:12:00Z"),
        run("Frontend Deploy", 2, "2026-12-27T09:12:00Z"),
    ]
    verdicts = [decide(runs, NAMES, SHA, run_id).verdict for run_id in (1, 2)]
    assert verdicts == ["yield", "dispatch"]


def test_a_running_sibling_makes_the_dispatcher_yield() -> None:
    """The first deploy to finish leaves the suite to the one still running."""
    runs = [
        run("Deploy Backend", 1, "2026-12-27T09:12:00Z", None),
        run("Frontend Deploy", 2, "2026-12-27T09:11:00Z"),
    ]
    assert decide(runs, NAMES, SHA, 2).verdict == "yield"


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out"])
def test_a_failed_sibling_stops_the_suite(conclusion: str) -> None:
    """A half-deployed commit is reported as failed, not verified."""
    runs = [
        run("Deploy Backend", 1, "2026-12-27T09:10:00Z", conclusion),
        run("Frontend Deploy", 2, "2026-12-27T09:11:00Z"),
    ]
    decision = decide(runs, NAMES, SHA, 2)
    assert decision.verdict == "failed"
    assert conclusion in decision.reason


def test_a_repeated_deploy_replaces_its_failed_run() -> None:
    """Only the newest run of a workflow on the commit counts."""
    runs = [
        run("Deploy Backend", 1, "2026-12-27T09:10:00Z", "failure"),
        run("Frontend Deploy", 2, "2026-12-27T09:11:00Z"),
        run("Deploy Backend", 3, "2026-12-27T09:20:00Z"),
    ]
    assert decide(runs, NAMES, SHA, 3).verdict == "dispatch"


def test_other_commits_and_workflows_are_ignored() -> None:
    """A single deploy owns the suite whatever else runs on the branch."""
    runs = [
        run("Deploy Backend", 1, "2026-12-27T09:10:00Z"),
        run("CI", 2, "2026-12-27T09:20:00Z", None),
        run("Frontend Deploy", 3, "2026-12-27T09:20:00Z", None, OTHER),
    ]
    assert decide(runs, NAMES, SHA, 1).verdict == "dispatch"


def test_the_triggering_run_counts_as_finished_in_a_stale_listing() -> None:
    """A listing that lags behind the completion event does not strand the suite."""
    runs = [
        run("Deploy Backend", 1, "2026-12-27T09:10:00Z", None),
        run("Frontend Deploy", 2, "2026-12-27T09:11:00Z"),
    ]
    assert decide(runs, NAMES, SHA, 1).verdict == "dispatch"


def test_an_empty_listing_dispatches() -> None:
    """With no evidence of a sibling the suite still runs."""
    assert decide([], NAMES, SHA, 1).verdict == "dispatch"


def test_main_prints_the_verdict_and_reason(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command line prints a tab separated verdict and reason."""
    listing = {"workflow_runs": [run("Deploy Backend", 1, "2026-12-27T09:10:00Z")]}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(listing)))
    monkeypatch.setattr(sys, "argv", ["x", SHA, "1", ", ".join(NAMES)])
    assert main() == 0
    assert capsys.readouterr().out.startswith("dispatch\t")


@pytest.mark.parametrize(
    ("argv", "stdin"),
    [
        (["x"], "{}"),
        (["x", SHA, "abc", "Deploy Backend"], "{}"),
        (["x", SHA, "1", "Deploy Backend"], "not json"),
        (["x", SHA, "1", "Deploy Backend"], "[]"),
    ],
)
def test_main_rejects_bad_input(
    argv: list[str], stdin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bad usage and bad input exit with 2."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    monkeypatch.setattr(sys, "argv", argv)
    assert main() == 2
