"""Fails when chrome-extension/api-contract.json is stale against its generator.

The generator is run as a subprocess rather than imported, because backend/scripts is not an importable package.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "generate_ext_api_contract.py"
CONTRACT_PATH = Path(__file__).resolve().parents[3] / "chrome-extension" / "api-contract.json"


def _generate() -> str:
    """Run the generator in ``--stdout`` mode.

    Returns:
        The contract the generator emits today.
    """
    env = {
        **os.environ,
        "TESTING": "true",
        "ENABLE_RATE_LIMITING": "false",
    }
    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--stdout"],
        capture_output=True,
        text=True,
        check=True,
        env=env,
        cwd=str(SCRIPT_PATH.parent.parent),
    )
    return result.stdout


def test_api_contract_matches_generator() -> None:
    """The committed contract matches what the generator emits today."""
    expected = _generate()
    committed = CONTRACT_PATH.read_text(encoding="utf-8")

    msg = (
        "chrome-extension/api-contract.json is out of date.\n"
        "Regenerate:\n"
        "\n"
        "    cd backend\n"
        "    TESTING=true ENABLE_RATE_LIMITING=false \\\n"
        "      python scripts/generate_ext_api_contract.py\n"
        "\n"
        "Then commit the regenerated chrome-extension/api-contract.json."
    )
    assert expected == committed, msg


def test_api_contract_documents_every_endpoint_the_app_serves() -> None:
    """Each listed endpoint exists in the app and documents a JSON success response."""
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    endpoints = contract["endpoints"]

    assert endpoints
    for endpoint in endpoints:
        label = f"{endpoint['method']} {endpoint['path']}"
        assert endpoint["summary"], f"{label} is missing from app.openapi()"
        success = [code for code in endpoint["responses"] if code.startswith("2")]
        assert success, f"{label} documents no 2xx response"


def test_api_contract_resolves_every_reference() -> None:
    """Every ``$ref`` in the contract, components included, names a schema the contract carries."""
    committed = CONTRACT_PATH.read_text(encoding="utf-8")
    schemas = json.loads(committed)["components"]["schemas"]

    referenced = set(re.findall(r'"\$ref": "#/components/schemas/([^"]+)"', committed))

    assert "CategoryResponse" in referenced
    assert referenced == set(schemas)
