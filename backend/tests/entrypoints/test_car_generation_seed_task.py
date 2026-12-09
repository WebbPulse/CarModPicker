"""The car generation seed runs as a worker task Terraform invokes, never on an API cold start."""

from __future__ import annotations

import json
from typing import List

import pytest
from fastapi.testclient import TestClient

from app.common.composition import api, worker
from app.common.core.config import settings
from app.common.seeds import init_cars
from app.common.seeds.car_generations import seed_data_sha256

VOTES_STREAM = "arn:aws:dynamodb:us-west-2:748861776298:table/carmodpicker-staging-votes/stream/2026-01-01T00:00:00.000"


class SeedRecorder:
    """Stands in for `init_car_generations`, counting the runs."""

    def __init__(self) -> None:
        """Start with no runs recorded."""
        self.runs: List[None] = []

    def __call__(self) -> None:
        """Record one run."""
        self.runs.append(None)


@pytest.fixture
def seed(monkeypatch: pytest.MonkeyPatch) -> SeedRecorder:
    """Replace the seeder with a recorder for the length of one test.

    Args:
        monkeypatch: Pytest's patcher.

    Returns:
        The recorder now standing in for `init_car_generations`.
    """
    recorder = SeedRecorder()
    monkeypatch.setattr(init_cars, "init_car_generations", recorder)
    return recorder


def _worker_client() -> TestClient:
    """The worker application over a one-route table and a target that answers nothing.

    Returns:
        A client that reports server errors as responses rather than raising them.
    """

    async def target(_event: object) -> worker.BatchEnvelope:
        """Answer an empty envelope."""
        return {"batchItemFailures": []}

    routes = worker.load_routes(
        {worker.WORKER_ROUTES_ENV: json.dumps([{"source_arn": VOTES_STREAM, "consumer": "catalog-votes-consumer"}])}
    )
    app = worker.build_app(worker.Dispatcher(routes, {"catalog-votes-consumer": target}))
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.unit
def test_the_seed_task_runs_the_seed_and_answers_its_digest(seed: SeedRecorder) -> None:
    """A task carrying the bundled data's digest seeds once and echoes the digest."""
    digest = seed_data_sha256()

    response = _worker_client().post("/events", json={"task": "seed-car-generations", "seed_data_sha256": digest})

    assert response.status_code == 200
    assert response.json() == {"task": "seed-car-generations", "seed_data_sha256": digest}
    assert len(seed.runs) == 1


@pytest.mark.unit
def test_a_seed_task_for_other_data_fails_without_seeding(seed: SeedRecorder) -> None:
    """A digest the bundled data does not match is a 500, which the adapter makes a function error."""
    response = _worker_client().post("/events", json={"task": "seed-car-generations", "seed_data_sha256": "0" * 64})

    assert response.status_code == 500
    assert seed.runs == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "event",
    [
        {"task": "drop-tables", "seed_data_sha256": "0" * 64},
        {"task": "seed-car-generations"},
        {"task": "seed-car-generations", "seed_data_sha256": "not-a-digest"},
    ],
)
def test_a_malformed_task_fails_without_seeding(seed: SeedRecorder, event: dict[str, str]) -> None:
    """An unknown task or a missing or malformed digest is a function error, never a silent success."""
    response = _worker_client().post("/events", json=event)

    assert response.status_code >= 500
    assert seed.runs == []


@pytest.mark.unit
def test_a_seed_failure_fails_the_task(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker does not swallow a seed error, so Terraform sees the invocation fail."""

    def broken() -> None:
        """Fail as a throttled write would."""
        raise RuntimeError("throttled")

    monkeypatch.setattr(init_cars, "init_car_generations", broken)

    response = _worker_client().post(
        "/events", json={"task": "seed-car-generations", "seed_data_sha256": seed_data_sha256()}
    )

    assert response.status_code == 500


@pytest.mark.unit
def test_the_seed_digest_covers_every_seed_file_by_name_and_content() -> None:
    """The digest is the one `terraform/car_generation_seed.tf` computes over the same files."""
    import hashlib
    from importlib.resources import files

    seed_dir = files("app.common.seeds").joinpath("car_generations_seed")
    names = sorted(entry.name for entry in seed_dir.iterdir() if entry.name.endswith(".json"))
    lines = "".join(f"{name}\t{hashlib.sha256(seed_dir.joinpath(name).read_bytes()).hexdigest()}\n" for name in names)

    assert len(names) > 0
    assert seed_data_sha256() == hashlib.sha256(lines.encode("utf-8")).hexdigest()


@pytest.mark.unit
@pytest.mark.parametrize("run_startup_tasks", [False, True])
def test_the_api_seeds_on_startup_only_when_run_startup_tasks_is_set(
    monkeypatch: pytest.MonkeyPatch, seed: SeedRecorder, run_startup_tasks: bool
) -> None:
    """The composed API never seeds with `RUN_STARTUP_TASKS` false, which every Lambda sets."""
    monkeypatch.setattr(settings, "RUN_STARTUP_TASKS", run_startup_tasks)

    with TestClient(api.build_app()):
        pass

    assert len(seed.runs) == (1 if run_startup_tasks else 0)
