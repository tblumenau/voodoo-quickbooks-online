#!/usr/bin/env python3
"""Generate the committed OpenAPI description used by tools and documentation.

FastAPI builds its schema from route signatures, Pydantic models, and route
docstrings.  This script supplies safe placeholder configuration so application
construction cannot contact QBO or Voodoo.  Run normally to refresh
``docs/openapi.json`` or with ``--check`` in validation/CI to detect drift.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet


def _prepare_environment(root: Path, state_db: Path) -> None:
    """Supply isolated settings required to construct the app and its schema.

    These values intentionally override the caller's environment for this short
    process. That makes schema generation predictable even if a developer's
    shell currently contains live credentials, a production database path, or
    ``DRY_RUN=false``. The caller's parent shell is never modified.
    """

    os.environ.update(
        {
            "INBOUND_AUTH_TYPE": "api_key",
            "INBOUND_API_KEY": "openapi-generation-only",
            "CALLBACK_AUTH_TYPE": "api_key",
            "VOODOO_CALLBACK_API_KEY": "openapi-generation-only",
            "DRY_RUN": "true",
            "QBO_WORKER_ENABLED": "false",
            "QBO_WEBHOOK_REQUIRE_SIGNATURE": "false",
            "QBO_TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "QBO_RULES_FILE": str(root / "config/qbo_rules.yaml"),
            "QBO_ITEM_MAP_FILE": str(root / "config/item_locations.csv"),
            "STATE_DB": str(state_db),
            "LOG_FILE": "",
        }
    )


def main() -> int:
    """Generate or compare the stable, human-readable OpenAPI JSON file."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    with tempfile.TemporaryDirectory(prefix="voodoo-qbo-openapi-") as temp_dir:
        _prepare_environment(root, Path(temp_dir) / "state.sqlite3")
        from voodoo_quickbooks_online.app import create_app

        text = json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"
        destination = root / "docs/openapi.json"
        if args.check:
            if not destination.is_file() or destination.read_text() != text:
                raise SystemExit(
                    "docs/openapi.json is out of date; run scripts/generate_openapi.py"
                )
            return 0
        destination.write_text(text)
    return 0


if __name__ == "__main__":
    # Returning an integer makes this script straightforward to call from the
    # Makefile and CI while preserving normal shell exit codes.
    raise SystemExit(main())
