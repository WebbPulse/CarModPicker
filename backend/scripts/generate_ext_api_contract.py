#!/usr/bin/env python3
"""Chrome extension API contract generator.

Generates ``chrome-extension/api-contract.json`` from ``app.openapi()`` for the
endpoints the extension calls. ``EXTENSION_ENDPOINTS`` mirrors
``chrome-extension/src/background.ts``; any change to it requires regenerating
the contract.

Usage:

    cd backend
    TESTING=true ENABLE_RATE_LIMITING=false python scripts/generate_ext_api_contract.py
    TESTING=true ENABLE_RATE_LIMITING=false python scripts/generate_ext_api_contract.py --stdout

The drift guard (``backend/tests/common/test_ext_api_contract_up_to_date.py``)
runs this script with ``--stdout`` and asserts the output matches the committed
file byte for byte. It runs the script as a subprocess because
``backend/scripts`` is not on ``sys.path`` for the test process.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Literal, TypedDict

MAX_INLINE_DEPTH: int = 3

REPO_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_PATH = REPO_ROOT / "chrome-extension" / "api-contract.json"
REGENERATE_COMMAND = "cd backend && TESTING=true ENABLE_RATE_LIMITING=false python scripts/generate_ext_api_contract.py"

HttpMethod = Literal["GET", "POST"]

EXTENSION_ENDPOINTS: list[tuple[HttpMethod, str]] = [
    ("GET", "/api/users/me"),
    ("GET", "/api/categories"),
    ("GET", "/api/retailers"),
    ("POST", "/api/retailers/get-or-create"),
    ("GET", "/api/parts/check-url"),
    ("GET", "/api/parts/{entity_id}"),
    ("GET", "/api/parts/find-by-part-manufacturer-and-part-number"),
    ("POST", "/api/parts/{part_id}/append-images"),
    ("POST", "/api/parts"),
    ("POST", "/api/parts/{part_id}/listings"),
    ("GET", "/api/part-manufacturers"),
    ("POST", "/api/part-manufacturers"),
    ("GET", "/api/car-generations"),
    ("GET", "/api/images/by-source-url"),
    ("POST", "/api/images/upload"),
    ("POST", "/api/images/fetch-from-url"),
    ("POST", "/api/crawled-pages/scrape"),
]


class ContractParameter(TypedDict):
    """One path, query or header parameter of an endpoint."""

    name: str
    location: str
    required: bool
    schema: dict[str, Any]


class ContractResponse(TypedDict):
    """One documented response of an endpoint."""

    description: str
    schema: dict[str, Any] | None


class ContractEndpoint(TypedDict):
    """One endpoint the extension calls, with its schemas inlined."""

    method: HttpMethod
    path: str
    summary: str | None
    description: str | None
    parameters: list[ContractParameter]
    request_body: dict[str, Any] | None
    responses: dict[str, ContractResponse]


class ContractComponents(TypedDict):
    """The component schemas the endpoints still reference by ``$ref``."""

    schemas: dict[str, dict[str, Any]]


class ApiContract(TypedDict):
    """The whole generated contract document."""

    generated_from: str
    regenerate: str
    endpoints: list[ContractEndpoint]
    components: ContractComponents


def resolve_ref(ref: str, schemas: dict[str, Any]) -> dict[str, Any]:
    """Resolve a JSON Schema ``$ref`` such as ``#/components/schemas/PartRead``.

    Args:
        ref: The reference string.
        schemas: The OpenAPI ``components.schemas`` mapping.

    Returns:
        The referenced schema, or an empty schema when the name is unknown.
    """
    name = ref.rsplit("/", 1)[-1]
    return schemas.get(name, {})


def flatten_schema(schema: dict[str, Any], schemas: dict[str, Any], depth: int = 0) -> dict[str, Any]:
    """Inline ``$ref`` references up to depth 3 so each endpoint stands alone.

    Args:
        schema: The schema to flatten.
        schemas: The OpenAPI ``components.schemas`` mapping.
        depth: The current nesting depth.

    Returns:
        The schema with references inlined to the depth limit.
    """
    if depth > MAX_INLINE_DEPTH:
        return schema
    if "$ref" in schema:
        return flatten_schema(resolve_ref(schema["$ref"], schemas), schemas, depth + 1)
    if "properties" in schema:
        return {
            **schema,
            "properties": {k: flatten_schema(v, schemas, depth + 1) for k, v in schema["properties"].items()},
        }
    return schema


def _json_schema(content_holder: dict[str, Any], schemas: dict[str, Any]) -> dict[str, Any] | None:
    """Read and flatten the ``application/json`` schema of a body or response.

    Args:
        content_holder: An OpenAPI request body or response object.
        schemas: The OpenAPI ``components.schemas`` mapping.

    Returns:
        The flattened schema, or None when there is no JSON schema.
    """
    schema = content_holder.get("content", {}).get("application/json", {}).get("schema")
    return flatten_schema(schema, schemas) if schema else None


def build_endpoint(method: HttpMethod, path: str, spec: dict[str, Any]) -> ContractEndpoint:
    """Describe one extension endpoint from the OpenAPI document.

    Args:
        method: The HTTP method.
        path: The route path as it appears in the OpenAPI document.
        spec: The full OpenAPI document.

    Returns:
        The endpoint's contract entry.
    """
    schemas = spec.get("components", {}).get("schemas", {})
    op = spec.get("paths", {}).get(path, {}).get(method.lower(), {})
    request_body = op.get("requestBody")
    return {
        "method": method,
        "path": path,
        "summary": op.get("summary"),
        "description": op.get("description"),
        "parameters": [
            {
                "name": p.get("name", "?"),
                "location": p.get("in", "?"),
                "required": bool(p.get("required", False)),
                "schema": p.get("schema", {}),
            }
            for p in op.get("parameters", [])
        ],
        "request_body": _json_schema(request_body, schemas) if request_body else None,
        "responses": {
            status: {"description": resp.get("description", ""), "schema": _json_schema(resp, schemas)}
            for status, resp in sorted(op.get("responses", {}).items())
        },
    }


def find_refs(node: object) -> set[str]:
    """Collect the component names every ``$ref`` under a node points at.

    Args:
        node: Any JSON value.

    Returns:
        The referenced component schema names.
    """
    if isinstance(node, list):
        return {name for child in node for name in find_refs(child)}
    if not isinstance(node, dict):
        return set()
    names = {name for child in node.values() for name in find_refs(child)}
    ref = node.get("$ref")
    if isinstance(ref, str):
        names.add(ref.rsplit("/", 1)[-1])
    return names


def referenced_schemas(root: object, schemas: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Gather every component schema reachable from a node by ``$ref``.

    Args:
        root: The JSON value whose references must resolve.
        schemas: The OpenAPI ``components.schemas`` mapping.

    Returns:
        The reachable schemas by name, including those other components reference.

    Raises:
        KeyError: A reference names a schema the OpenAPI document lacks.
    """
    found: dict[str, dict[str, Any]] = {}
    pending = find_refs(root)
    while pending:
        name = pending.pop()
        found[name] = schemas[name]
        pending |= find_refs(schemas[name]) - found.keys()
    return found


def build_contract(spec: dict[str, Any]) -> ApiContract:
    """Build the contract for every endpoint the extension calls.

    Args:
        spec: The full OpenAPI document.

    Returns:
        The contract document.
    """
    endpoints = [build_endpoint(method, path, spec) for method, path in EXTENSION_ENDPOINTS]
    schemas = spec.get("components", {}).get("schemas", {})
    return {
        "generated_from": "app.openapi(); do not edit by hand",
        "regenerate": REGENERATE_COMMAND,
        "endpoints": endpoints,
        "components": {"schemas": referenced_schemas(endpoints, schemas)},
    }


def render_contract(contract: ApiContract) -> str:
    """Serialize the contract deterministically.

    Args:
        contract: The contract document.

    Returns:
        Indented JSON with sorted keys and a trailing newline.
    """
    return json.dumps(contract, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def generate_contract_json() -> str:
    """Produce the full ``api-contract.json`` content from the live app.

    ``backend/`` is put on ``sys.path`` first so ``from app.main import app``
    works from any cwd. The import is function-scope because ``TESTING`` and
    ``ENABLE_RATE_LIMITING`` must be set before ``app.main`` is imported.

    Returns:
        The rendered contract.
    """
    backend_dir = str(Path(__file__).resolve().parents[1])
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    from app.main import app  # noqa: PLC0415

    return render_contract(build_contract(app.openapi()))


def main() -> None:
    """Write the generated contract to ``chrome-extension/api-contract.json``, or to stdout."""
    parser = argparse.ArgumentParser(description="Generate the Chrome extension API contract from app.openapi().")
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Emit the JSON to stdout instead of writing chrome-extension/api-contract.json.",
    )
    args = parser.parse_args()

    contract = generate_contract_json()

    if args.stdout:
        sys.stdout.write(contract)
    else:
        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(contract, encoding="utf-8")
        sys.stdout.write(f"Wrote {OUTPUT_PATH} ({len(contract)} chars)\n")


if __name__ == "__main__":
    main()
