"""The post-deploy suite's cleanup signs in as nobody when it mints, and sweeps only locally (SEC-88)."""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

import httpx
import pytest

if TYPE_CHECKING:
    from collections.abc import Mapping

E2E_DIRECTORY = Path(__file__).resolve().parents[2] / "e2e"
HELPER = E2E_DIRECTORY / "e2e_cleanup.py"
STALE_STAMP = "2020-01-01T00:00:00+00:00"
FRESH_STAMP = "2099-01-01T00:00:00+00:00"


@pytest.fixture(scope="module")
def cleanup() -> ModuleType:
    """The suite's cleanup helper, loaded by path because `e2e` is not a package.

    Returns:
        The loaded module.
    """
    spec = importlib.util.spec_from_file_location("e2e_cleanup", HELPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class CredentialsReadError(AssertionError):
    """The cleanup read a durable credential it must never need."""


@dataclass(frozen=True)
class MintingEnvironment:
    """A staging-like environment whose durable credentials fail the test when read."""

    mint_enabled: bool = True

    @property
    def user_email(self) -> str:
        """Fail the test: a minting cleanup must not read the durable address.

        Raises:
            CredentialsReadError: Always.
        """
        msg = "user_email"
        raise CredentialsReadError(msg)

    @property
    def user_password(self) -> str:
        """Fail the test: a minting cleanup must not read the durable password.

        Raises:
            CredentialsReadError: Always.
        """
        msg = "user_password"
        raise CredentialsReadError(msg)


@dataclass(frozen=True)
class LocalEnvironment:
    """The local stack, which cannot mint."""

    mint_enabled: bool = False


@dataclass
class FakeClient:
    """A signed-in client that serves canned lists and records every call."""

    listings: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    delete_status: int = 204
    deleted: list[str] = field(default_factory=list)
    closed: bool = False

    def get(self, path: str, *, params: Mapping[str, int]) -> httpx.Response:
        """Serve the canned listing for a collection.

        Args:
            path: The collection path.
            params: The query parameters, unused.

        Returns:
            A 200 carrying the listing.
        """
        del params
        return httpx.Response(200, json=self.listings.get(path, []))

    def delete(self, path: str) -> httpx.Response:
        """Record a delete.

        Args:
            path: The deleted path.

        Returns:
            A response with the configured status.
        """
        self.deleted.append(path)
        return httpx.Response(self.delete_status)

    def close(self) -> None:
        """Record that the client was closed."""
        self.closed = True


@dataclass
class SignInSpy:
    """Counts sign ins and hands out one client."""

    client: FakeClient | None
    calls: int = 0

    def __call__(self) -> FakeClient | None:
        """Sign in.

        Returns:
            The configured client, or None for a failed sign in.
        """
        self.calls += 1
        return self.client


@pytest.mark.parametrize("phase", ["start", "end"])
def test_a_minting_run_signs_in_as_nobody(cleanup: ModuleType, phase: str) -> None:
    """Neither pass signs in or reads the durable credentials when the run mints.

    Args:
        cleanup: The helper under test.
        phase: The cleanup pass.
    """
    spy = SignInSpy(FakeClient())

    result = cleanup.run_cleanup(MintingEnvironment(), phase, ["/api/parts/1"], spy)

    assert result == ""
    assert spy.calls == 0
    assert spy.client is not None
    assert spy.client.deleted == []


def test_the_local_start_pass_sweeps_only_stale_e2e_resources(cleanup: ModuleType) -> None:
    """The local start pass deletes old `e2e-` rows and keeps fresh or foreign ones.

    Args:
        cleanup: The helper under test.
    """
    client = FakeClient(
        listings={
            "/api/build-lists": [
                {"id": "old", "name": "e2e-old", "created_at": STALE_STAMP},
                {"id": "new", "name": "e2e-new", "created_at": FRESH_STAMP},
                {"id": "mine", "name": "real list", "created_at": STALE_STAMP},
                {"id": "undated", "name": "e2e-undated"},
            ],
        }
    )
    spy = SignInSpy(client)

    result = cleanup.run_cleanup(LocalEnvironment(), "start", [], spy)

    assert result == ""
    assert spy.calls == 1
    assert client.deleted == ["/api/build-lists/old"]
    assert client.closed


def test_the_local_end_pass_deletes_what_the_run_tracked(cleanup: ModuleType) -> None:
    """The local end pass deletes each tracked path and reports a refused delete.

    Args:
        cleanup: The helper under test.
    """
    client = FakeClient(delete_status=403)
    spy = SignInSpy(client)

    result = cleanup.run_cleanup(LocalEnvironment(), "end", ["/api/parts/1"], spy)

    assert client.deleted == ["/api/parts/1"]
    assert result == "DELETE /api/parts/1 answered 403"
    assert client.closed


def test_a_failed_local_sign_in_is_reported(cleanup: ModuleType) -> None:
    """A local sign in that fails sweeps nothing and says so.

    Args:
        cleanup: The helper under test.
    """
    result = cleanup.run_cleanup(LocalEnvironment(), "start", [], SignInSpy(None))

    assert result == cleanup.NO_SIGN_IN


def test_tracked_paths_are_deleted_newest_first(cleanup: ModuleType) -> None:
    """A child is deleted before the parent it was created under, and a 404 counts as gone.

    Args:
        cleanup: The helper under test.
    """
    client = FakeClient(delete_status=404)

    problems = cleanup.delete_tracked(client, ["/api/build-lists/1", "/api/build-logs/posts/2"])

    assert problems == []
    assert client.deleted == ["/api/build-logs/posts/2", "/api/build-lists/1"]


def test_a_resource_is_stale_only_when_created_before_the_cutoff(cleanup: ModuleType) -> None:
    """A resource created a second before the cutoff is stale and one a second after is not.

    Args:
        cleanup: The helper under test.
    """
    stale = {"created_at": "2027-01-15T07:59:59+00:00"}
    fresh = {"created_at": "2027-01-15T08:00:01+00:00"}
    cutoff = 1_800_000_000.0

    assert not cleanup.created_after(stale, cutoff)
    assert cleanup.created_after(fresh, cutoff)
