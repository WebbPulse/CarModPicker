"""What the post-deploy suite deletes after itself, and who it signs in as to do it.

On a stage that mints (staging) every write is made by the run's own ephemeral user. The
`track` fixture deletes each one at test teardown while that user still exists, and the
`webbpulse.e2e` plugin deletes the user itself and sweeps the stale ones, so the session
cleanup hook signs in as nobody. Only the local stack, which cannot mint, still signs in as
its seeded e2e user to sweep what a run left behind (SEC-88).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Final, Literal, Protocol

import httpx

STALE_SECONDS: Final = 3600
"""How old an `e2e-` resource must be before the start sweep treats it as abandoned."""

SWEEP_PREFIX: Final = "e2e-"
"""The name prefix every resource the suite creates carries."""

SWEEPABLE_COLLECTIONS: Final = (
    ("/api/build-lists", "/api/build-lists/{id}", "name"),
    ("/api/part-manufacturers", "/api/part-manufacturers/{id}", "name"),
)
"""Each listable collection the start sweep reads: list path, delete path template, name field."""

DELETED_STATUSES: Final = frozenset({200, 202, 204, 404})
"""The statuses that mean a resource is gone after a delete."""

NO_SIGN_IN: Final = "the local e2e user could not sign in, so nothing was swept"
"""The leftover reported when the local cleanup sign in fails."""

Phase = Literal["start", "end"]
"""The two points at which the plugin calls the cleanup hook."""


class CleanupClient(Protocol):
    """The part of `webbpulse.e2e.client.E2EClient` the cleanup uses."""

    def get(self, path: str, *, params: Mapping[str, int]) -> httpx.Response:
        """Send a GET.

        Args:
            path: The API path.
            params: The query parameters.

        Returns:
            The response.
        """
        ...

    def delete(self, path: str) -> httpx.Response:
        """Send a DELETE.

        Args:
            path: The API path.

        Returns:
            The response.
        """
        ...

    def close(self) -> None:
        """Close the client."""
        ...


class Deleter(Protocol):
    """A client that can delete, such as the plugin's signed-in `api` client."""

    def delete(self, path: str) -> httpx.Response:
        """Send a DELETE.

        Args:
            path: The API path.

        Returns:
            The response.
        """
        ...


class CleanupEnvironment(Protocol):
    """The part of `webbpulse.e2e.E2EEnvironment` that decides how the cleanup runs."""

    @property
    def mint_enabled(self) -> bool:
        """Whether the run creates its own ephemeral user."""
        ...


SignIn = Callable[[], CleanupClient | None]
"""Builds a signed-in client for the local sweep, or returns None when the sign in failed."""


def delete_quietly(client: Deleter, path: str) -> str:
    """Delete one resource, describing why it could not be deleted.

    Args:
        client: A signed-in client.
        path: The resource's delete path.

    Returns:
        An empty string when the resource is gone, else what went wrong.
    """
    try:
        response = client.delete(path)
    except Exception as error:  # noqa: BLE001
        return f"DELETE {path} raised {type(error).__name__}"
    if response.status_code in DELETED_STATUSES:
        return ""
    return f"DELETE {path} answered {response.status_code}"


def delete_tracked(client: Deleter, paths: Sequence[str]) -> list[str]:
    """Delete what one test tracked, newest first so a child goes before its parent.

    Args:
        client: The client that created the resources, signed in as their owner.
        paths: The delete paths, in the order they were tracked.

    Returns:
        A description of each resource that could not be deleted.
    """
    return [problem for path in reversed(paths) if (problem := delete_quietly(client, path))]


def created_after(item: Mapping[str, object], cutoff: float) -> bool:
    """Whether a listed resource was created after the stale cutoff.

    An unparseable or absent timestamp counts as recent, so a resource another run may
    still be using is never deleted on a guess.

    Args:
        item: One listed resource.
        cutoff: The epoch second before which a resource is stale.

    Returns:
        True unless the resource is known to be older than the cutoff.
    """
    raw = item.get("created_at")
    if not raw:
        return True
    try:
        stamp = datetime.fromisoformat(str(raw))
    except ValueError:
        return True
    return stamp.timestamp() > cutoff


def _listed_items(response: httpx.Response) -> list[Mapping[str, object]]:
    """The resources a list response carries, whether bare or wrapped in `items` or `data`.

    Args:
        response: A successful list response.

    Returns:
        Every listed resource that is an object.
    """
    try:
        body: object = response.json()
    except ValueError:
        return []
    if isinstance(body, Mapping):
        body = body.get("items") or body.get("data") or []
    if not isinstance(body, list):
        return []
    return [item for item in body if isinstance(item, Mapping)]


def sweep_stale(client: CleanupClient, prefix: str, *, now: float | None = None) -> list[str]:
    """Delete `prefix` resources older than an hour that a died-mid-way run left behind.

    Listed rather than remembered: the run that created them is gone, so the only handle
    left is the prefix on the name. Anything newer than the cutoff is left alone, because a
    concurrent run owns it.

    Args:
        client: A signed-in client.
        prefix: The name prefix of the suite's resources.
        now: The current epoch second, defaulting to the clock.

    Returns:
        A description of each list or delete that failed.
    """
    leftovers: list[str] = []
    cutoff = (time.time() if now is None else now) - STALE_SECONDS
    for collection, template, name_field in SWEEPABLE_COLLECTIONS:
        try:
            response = client.get(collection, params={"limit": 100})
        except Exception as error:  # noqa: BLE001
            leftovers.append(f"GET {collection} raised {type(error).__name__}")
            continue
        if response.status_code != httpx.codes.OK:
            continue
        for item in _listed_items(response):
            name = str(item.get(name_field, ""))
            identifier = str(item.get("id", ""))
            if not name.startswith(prefix) or not identifier or created_after(item, cutoff):
                continue
            problem = delete_quietly(client, template.replace("{id}", identifier))
            if problem:
                leftovers.append(problem)
    return leftovers


def run_cleanup(env: CleanupEnvironment, phase: Phase, created: Sequence[object], sign_in: SignIn) -> str:
    """Sweep stale resources at the start and this run's at the end, signing in only locally.

    A minting run signs in as nobody: `track` already deleted each resource while its
    ephemeral owner existed, and the plugin deletes and sweeps the ephemeral users. Signing
    in as the durable account to sweep would be the only reason a minting run touched it.

    Args:
        env: The environment under test.
        phase: Which pass the plugin is running.
        created: The delete paths this run appended to `created_resources`.
        sign_in: Builds the local stack's signed-in client; never called when minting.

    Returns:
        A description of what could not be undone, empty when nothing was left.
    """
    if env.mint_enabled:
        return ""
    client = sign_in()
    if client is None:
        return NO_SIGN_IN
    try:
        if phase == "start":
            leftovers = sweep_stale(client, SWEEP_PREFIX)
        else:
            leftovers = [problem for item in created if (problem := delete_quietly(client, str(item)))]
    finally:
        client.close()
    return "; ".join(leftovers)
