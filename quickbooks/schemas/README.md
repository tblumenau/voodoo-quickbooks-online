# JSON Schemas

These files describe selected JSON shapes used by the example. A JSON Schema is
a machine-readable checklist for fields, types, required values, and nested
structure. The validation script uses them to catch accidental example drift.

They do not replace the current Intuit or Voodoo API documentation. Each schema
models only the subset this adapter demonstrates, and vendor/customer payloads
can contain additional fields.

## Included contracts

| Schema | Example use |
|---|---|
| `intuit-cloudevents-webhook.schema.json` | Current-style Intuit webhook array. |
| `intuit-legacy-webhook.schema.json` | Older `eventNotifications` webhook object. |
| `device-command-batch.schema.json` | Normalized request accepted by `/v1/commands`. |
| `voodoo-order-sync.schema.json` | Request accepted by `/v1/orders/sync`; a mapper result contains extra top-level metadata and is not itself this request. |
| `voodoo-callback.schema.json` | Selected device and business callback fields. |
| `qbo-item-location-map.schema.json` | Object representation of item-location mapping fields. |

The runtime API primarily uses Pydantic models in
`voodoo_quickbooks_online/models.py`; CSV and YAML have their own loaders. Keep a
schema, runtime model, example, and documentation aligned when changing a shared
contract.

For Order mode specifically, mapping returns an envelope containing fields such
as `mode`, `rule`, `order`, and `skipped`. The sync endpoint instead accepts
`order` plus lifecycle options such as `event_id`, `replace_existing`, and
`launch`. The worker performs that handoff internally. If you call the endpoint
yourself, build the endpoint request shown in `examples/normalized/voodoo_order.json`
rather than posting the complete mapper result.

## Validate locally

```bash
python scripts/validate_examples.py
```

This validates six selected schema/example pairs, parses rules/CSV, and parses all
JSON. It does not contact vendor services.

## Adapt a schema safely

1. Confirm the field in current official documentation and a sanitized sandbox.
2. Decide whether it is required by this adapter or merely allowed.
3. Update the runtime Pydantic/parser behavior when applicable.
4. Update the schema and a synthetic example.
5. Add focused success and rejection tests.
6. Run example validation and the full test suite.
7. Explain the field in the relevant novice guide.

Prefer allowing documented optional vendor fields without making them required.
A narrow sample should not imply that every possible vendor object has exactly
the same fields.
