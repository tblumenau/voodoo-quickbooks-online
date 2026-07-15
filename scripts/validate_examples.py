#!/usr/bin/env python3
"""Check that committed example/config files remain machine-readable.

The script validates selected JSON examples against their JSON Schemas, checks
the YAML/CSV samples have essential rows, and parses every JSON file.  It proves
structural consistency, not that sample identifiers exist in a customer's QBO
company or that a live Voodoo device accepts the resulting workflow.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

root = Path(__file__).resolve().parents[1]

# Pairs are explicit so a newly added schema is not accidentally claimed as
# covered until a representative example is chosen for it.
pairs = [
    (
        root / "quickbooks/schemas/intuit-cloudevents-webhook.schema.json",
        root / "examples/qbo/webhook_cloudevents.json",
    ),
    (
        root / "quickbooks/schemas/intuit-legacy-webhook.schema.json",
        root / "examples/qbo/webhook_legacy.json",
    ),
    (
        root / "quickbooks/schemas/device-command-batch.schema.json",
        root / "examples/normalized/device_commands.json",
    ),
    (
        root / "quickbooks/schemas/voodoo-order-sync.schema.json",
        root / "examples/normalized/voodoo_order.json",
    ),
    (
        root / "quickbooks/schemas/voodoo-callback.schema.json",
        root / "examples/callbacks/device_ack.json",
    ),
    (
        root / "quickbooks/schemas/voodoo-callback.schema.json",
        root / "examples/callbacks/order_item_complete.json",
    ),
]

for schema_path, example_path in pairs:
    schema = json.loads(schema_path.read_text())
    instance = json.loads(example_path.read_text())
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(instance)

with (root / "config/qbo_rules.yaml").open(encoding="utf-8") as handle:
    rules = yaml.safe_load(handle)
assert isinstance(rules.get("rules"), list) and rules["rules"]

with (root / "config/item_locations.csv").open(newline="", encoding="utf-8") as handle:
    rows = list(csv.DictReader(handle))
assert rows and all(row.get("item_id") or row.get("sku") or row.get("item_name") for row in rows)

for path in root.rglob("*.json"):
    # This broad pass also catches syntax errors in JSON files not yet paired
    # with a schema, including the generated OpenAPI document.
    json.loads(path.read_text())

print(f"Validated {len(pairs)} schema/example pairs, YAML, CSV, and all JSON files")
