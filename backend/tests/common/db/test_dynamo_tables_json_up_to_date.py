"""Pins terraform/dynamodb_tables.json against app/common/db/dynamo/tables.py.

The file is rendered by the shared `webbpulse-tables export-json`. Regenerate it from
`backend/` with `uv run webbpulse-tables export-json --specs app.common.db.dynamo.tables:TABLES
--out ../terraform/dynamodb_tables.json --no-stream-view-type` and commit the result
alongside the spec change. Streams are set in `terraform/dynamodb.tf`, so the export
leaves `stream_view_type` out.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Final

from webbpulse.ops.tables import EXIT_OK, EXPORT_JSON, main, render_table_definitions

from app.common.db.dynamo.tables import TABLES

BACKEND_DIR: Final = Path(__file__).resolve().parents[3]
SNAPSHOT_PATH: Final = BACKEND_DIR.parent / "terraform" / "dynamodb_tables.json"
SPECS: Final = "app.common.db.dynamo.tables:TABLES"


def test_dynamodb_tables_json_matches_specs() -> None:
    """The committed JSON is byte for byte what the shared exporter renders today."""
    assert SNAPSHOT_PATH.read_text(encoding="utf-8") == render_table_definitions(TABLES, include_stream=False), (
        "terraform/dynamodb_tables.json is out of date with app/common/db/dynamo/tables.py; "
        "regenerate it with webbpulse-tables export-json --no-stream-view-type"
    )


def test_the_export_command_reports_the_committed_file_current() -> None:
    """`webbpulse-tables export-json --check`, as documented, passes on the committed file."""
    stderr = io.StringIO()

    code = main(
        [
            EXPORT_JSON,
            "--specs",
            SPECS,
            "--import-path",
            str(BACKEND_DIR),
            "--out",
            str(SNAPSHOT_PATH),
            "--check",
            "--no-stream-view-type",
        ],
        stdout=io.StringIO(),
        stderr=stderr,
    )

    assert code == EXIT_OK, stderr.getvalue()


def test_dynamodb_tables_json_covers_every_spec() -> None:
    """Every declared table appears in the export with the right hash key and index names."""
    exported = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))

    assert set(exported) == {spec.logical_name for spec in TABLES}
    for spec in TABLES:
        definition = exported[spec.logical_name]
        assert definition["hash_key"] == spec.partition_key.name
        assert {index["name"] for index in definition["global_secondary_indexes"]} == {
            index.name for index in spec.gsis
        }
