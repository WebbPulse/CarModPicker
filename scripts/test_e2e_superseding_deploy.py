"""Tests for the superseding deploy finder used by the staging e2e dispatcher."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_superseding_deploy import (
    WorkflowRun,
    main,
    parse_workflow_names,
    superseding_sha,
)

NAMES = ["Deploy Backend", "Frontend Deploy"]
OLD = "17bf99e" + "0" * 33
NEW = "5da904b" + "0" * 33


def run(name: str, sha: str, created_at: str, run_id: int = 1) -> WorkflowRun:
    """Build a workflow run record."""
    return {"id": run_id, "name": name, "head_sha": sha, "created_at": created_at}


def test_names_are_split_and_trimmed() -> None:
    """Comma separated names lose whitespace and empty entries."""
    assert parse_workflow_names(" Deploy Backend, Frontend Deploy ,,") == NAMES


def test_older_commit_yields_to_a_newer_deploy() -> None:
    """The CAR-169 case: the old commit's dispatch sees the newer commit's deploy."""
    runs = [
        run("Deploy Backend", OLD, "2026-12-27T07:30:00Z", 1),
        run("Deploy Backend", NEW, "2026-12-27T07:40:00Z", 2),
    ]
    assert superseding_sha(runs, NAMES, OLD) == NEW


def test_newest_commit_owns_the_suite() -> None:
    """The commit of the newest deploy run gets no superseding commit."""
    runs = [
        run("Deploy Backend", OLD, "2026-12-27T07:30:00Z", 1),
        run("Frontend Deploy", NEW, "2026-12-27T07:40:00Z", 2),
        run("Deploy Backend", NEW, "2026-12-27T07:40:00Z", 3),
    ]
    assert superseding_sha(runs, NAMES, NEW) == ""


def test_unlisted_workflows_do_not_supersede() -> None:
    """A newer run of a workflow that is not a deploy is ignored."""
    runs = [
        run("Deploy Backend", OLD, "2026-12-27T07:30:00Z", 1),
        run("CI", NEW, "2026-12-27T07:40:00Z", 2),
    ]
    assert superseding_sha(runs, NAMES, OLD) == ""


def test_no_listed_runs_supersede_nothing() -> None:
    """An empty listing lets the dispatch proceed."""
    assert superseding_sha([], NAMES, OLD) == ""


def test_run_id_breaks_a_created_at_tie() -> None:
    """Runs created in the same second order by id."""
    runs = [
        run("Deploy Backend", NEW, "2026-12-27T07:40:00Z", 9),
        run("Frontend Deploy", OLD, "2026-12-27T07:40:00Z", 8),
    ]
    assert superseding_sha(runs, NAMES, OLD) == NEW


def test_main_prints_the_superseding_commit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The CLI reads a runs listing on stdin and prints the newer commit."""
    listing = {
        "workflow_runs": [
            run("Deploy Backend", OLD, "a", 1),
            run("Frontend Deploy", NEW, "b", 2),
        ]
    }
    monkeypatch.setattr(
        sys,
        "argv",
        ["e2e_superseding_deploy.py", OLD, "Deploy Backend, Frontend Deploy"],
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(listing)))
    assert main() == 0
    assert capsys.readouterr().out.strip() == NEW


def test_main_rejects_input_without_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """A body that is not a runs listing is a usage error, not an empty answer."""
    monkeypatch.setattr(
        sys, "argv", ["e2e_superseding_deploy.py", OLD, "Deploy Backend"]
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"message": "Not Found"})))
    assert main() == 2
