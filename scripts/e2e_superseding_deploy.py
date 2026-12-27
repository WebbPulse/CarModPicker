"""Find the deploy run that supersedes a deployed commit's staging e2e dispatch.

The staging e2e suite is dispatched on the staging ref once a deploy finishes,
for that deploy's commit. When a later commit has already started deploying,
the earlier commit's suite would run its own checkout and OpenAPI spec against
the newer backend, which fails on every response the newer commit added. The
dispatcher yields instead, because the newer deploy's completion dispatches the
suite for the newer commit.

This reads a GitHub `actions/runs` listing on stdin and prints the head commit
of the most recently created run of a listed deploy workflow when it is not the
dispatched commit. It prints nothing when the dispatched commit owns the newest
deploy run. The caller still confirms that the printed commit is ahead of the
dispatched one before it yields.
"""

from __future__ import annotations

import json
import sys
from typing import TypedDict


class WorkflowRun(TypedDict, total=False):
    """The fields of a GitHub workflow run this script reads."""

    id: int
    name: str
    head_sha: str
    created_at: str


def parse_workflow_names(names: str) -> list[str]:
    """Split a comma separated list of workflow names.

    Args:
        names: Workflow names separated by commas, such as
            "Deploy Backend, Frontend Deploy".

    Returns:
        The non-empty names with surrounding whitespace removed.
    """
    return [name.strip() for name in names.split(",") if name.strip()]


def superseding_sha(
    runs: list[WorkflowRun], workflow_names: list[str], head_sha: str
) -> str:
    """Return the commit of the newest listed deploy run when it is not head_sha.

    Args:
        runs: Workflow runs on the branch, in any order.
        workflow_names: Names of the deploy workflows that count.
        head_sha: The commit the e2e dispatch would verify.

    Returns:
        The head commit of the most recently created run of a listed workflow,
        or an empty string when that run is on head_sha or no listed run exists.
    """
    listed = [
        run for run in runs if run.get("name") in workflow_names and run.get("head_sha")
    ]
    if not listed:
        return ""
    newest = max(listed, key=lambda run: (run.get("created_at", ""), run.get("id", 0)))
    newest_sha = newest.get("head_sha", "")
    return "" if newest_sha == head_sha else newest_sha


def main() -> int:
    """Read a runs listing on stdin and print the superseding commit, if any.

    Returns:
        0 on success, 2 on a usage error or input that is not a runs listing.
    """
    if len(sys.argv) != 3:
        print(
            "usage: e2e_superseding_deploy.py <head-sha> <workflow names>",
            file=sys.stderr,
        )
        return 2

    head_sha, names = sys.argv[1], sys.argv[2]
    try:
        listing = json.load(sys.stdin)
    except json.JSONDecodeError:
        print("stdin is not JSON", file=sys.stderr)
        return 2
    runs = listing.get("workflow_runs") if isinstance(listing, dict) else None
    if not isinstance(runs, list):
        print("stdin has no workflow_runs list", file=sys.stderr)
        return 2

    print(superseding_sha(runs, parse_workflow_names(names), head_sha))
    return 0


if __name__ == "__main__":
    sys.exit(main())
