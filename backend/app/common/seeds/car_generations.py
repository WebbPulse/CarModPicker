"""Lazy loader for the per-make car generation JSON under `car_generations_seed/`.

Callers must not mutate the returned dict: it is `lru_cache`d, so every call
hands back the same object.
"""

from __future__ import annotations

import functools
import hashlib
import json
from importlib.resources import files
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from importlib.resources.abc import Traversable

SEED_DIRECTORY = "car_generations_seed"
"""The package directory, under `app.common.seeds`, holding one JSON file per make."""


def _seed_files() -> list[Traversable]:
    """Every JSON file in the seed directory, sorted by name.

    Returns:
        The seed files in the order both the loader and the digest read them.
    """
    seed_dir = files("app.common.seeds").joinpath(SEED_DIRECTORY)
    return sorted((entry for entry in seed_dir.iterdir() if entry.name.endswith(".json")), key=lambda p: p.name)


@functools.lru_cache(maxsize=1)
def seed_data_sha256() -> str:
    """The digest of the seed data, computed exactly as `terraform/car_generation_seed.tf` does.

    One line per file, sorted by name, of the file name, a tab, and the hex SHA-256 of
    its bytes; the digest is the hex SHA-256 of those lines joined, each ending in a
    newline. Terraform sends its digest with the seed task, and the worker refuses the
    task when its own bundled data digests differently.

    Returns:
        The lowercase hex SHA-256 of the seed data.
    """
    lines = "".join(f"{entry.name}\t{hashlib.sha256(entry.read_bytes()).hexdigest()}\n" for entry in _seed_files())
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


@functools.lru_cache(maxsize=1)
def load_car_generations() -> dict:
    """Load and memoize the merged car generations dict from the seed directory.

    Each file is a single-key object keyed by make, and make keys must be unique
    across files.

    Returns:
        The merged mapping of make to its models.

    Raises:
        ValueError: A make key appears in more than one seed file.
    """
    merged: dict = {}
    for entry in _seed_files():
        payload = json.loads(entry.read_text(encoding="utf-8"))
        for make, models in payload.items():
            if make in merged:
                msg = f"Duplicate make key '{make}' across seed files (found again in {entry.name})"
                raise ValueError(msg)
            merged[make] = models
    return merged
