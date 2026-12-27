"""Decide whether a finished staging deploy dispatches the e2e suite.

Every deploy workflow that finishes on staging wakes the e2e dispatcher, so a
commit that touches both the backend and the frontend wakes it twice. Exactly
one of those runs may dispatch the suite, and only once every deploy of the
commit has finished green. The deploy that finished last owns the dispatch.

This reads a GitHub `actions/runs` listing on stdin and prints one line, the
verdict followed by a tab and the reason:

- `dispatch`: the triggering deploy finished last and every deploy is green.
- `yield`: another deploy is still running or finished later, and its own
  completion decides.
- `failed`: a deploy of the commit did not succeed, so staging does not hold
  the commit and the suite must not run.
"""

from __future__ import annotations

import json
import sys
from typing import Literal, NamedTuple, TypedDict

from e2e_superseding_deploy import parse_workflow_names

GREEN_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})


class DeployRun(TypedDict, total=False):
    """The fields of a GitHub workflow run this script reads."""

    id: int
    name: str
    head_sha: str
    status: str
    conclusion: str | None
    updated_at: str


class Decision(NamedTuple):
    """What the dispatcher does, and why."""

    verdict: Literal["dispatch", "yield", "failed"]
    reason: str


def decide(
    runs: list[DeployRun], workflow_names: list[str], head_sha: str, run_id: int
) -> Decision:
    """Decide whether the deploy run that woke the dispatcher owns the suite.

    Only the newest run of each listed workflow on the commit counts, so a
    deploy that was started again replaces its earlier run. The triggering run
    has finished by definition, so a listing that still shows it running lags
    behind and that run finished last.

    Args:
        runs: Workflow runs on the commit, in any order.
        workflow_names: Names of the deploy workflows that count.
        head_sha: The deployed commit.
        run_id: The id of the deploy run whose completion woke the dispatcher.

    Returns:
        The verdict and the reason for it.
    """
    latest: dict[str, DeployRun] = {}
    for run in runs:
        name = run.get("name", "")
        if name not in workflow_names or run.get("head_sha") != head_sha:
            continue
        if name not in latest or run.get("id", 0) > latest[name].get("id", 0):
            latest[name] = run

    if not latest:
        return Decision("dispatch", "the listing holds no deploy of this commit")

    for name, run in latest.items():
        if run.get("status") != "completed" and run.get("id") != run_id:
            return Decision("yield", f"{name} run {run.get('id')} is still running")

    for name, run in latest.items():
        conclusion = run.get("conclusion")
        if run.get("id") != run_id and conclusion not in GREEN_CONCLUSIONS:
            return Decision("failed", f"{name} run {run.get('id')} ended {conclusion}")

    owner = max(
        latest.values(),
        key=lambda run: (
            run.get("status") != "completed",
            run.get("updated_at", ""),
            run.get("id", 0),
        ),
    )
    if owner.get("id") != run_id:
        return Decision(
            "yield", f"{owner.get('name')} run {owner.get('id')} finished last"
        )
    return Decision("dispatch", "every deploy is green and this one finished last")


def main() -> int:
    """Read a runs listing on stdin and print the verdict and its reason.

    Returns:
        0 on success, 2 on a usage error or input that is not a runs listing.
    """
    if len(sys.argv) != 4 or not sys.argv[2].isdigit():
        print(
            "usage: e2e_dispatch_decision.py <head-sha> <run-id> <workflow names>",
            file=sys.stderr,
        )
        return 2

    head_sha, run_id, names = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    try:
        listing = json.load(sys.stdin)
    except json.JSONDecodeError:
        print("stdin is not JSON", file=sys.stderr)
        return 2
    runs = listing.get("workflow_runs") if isinstance(listing, dict) else None
    if not isinstance(runs, list):
        print("stdin has no workflow_runs list", file=sys.stderr)
        return 2

    decision = decide(runs, parse_workflow_names(names), head_sha, run_id)
    print(f"{decision.verdict}\t{decision.reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
