# Editable integration configuration

This directory contains the two files most customer integrations change. They
keep business workflow and physical layout out of Python, so a new display line,
trigger, bin, or device is usually a small reviewable edit.

```text
QuickBooks entity
  -> qbo_rules.yaml decides whether and how to act
  -> item_locations.csv resolves each item to a physical Voodoo target
  -> normalized command or Voodoo Order
```

Neither file contains a credential. Keep secrets in `.env` or the deployment's
secret manager.

## `qbo_rules.yaml`: business behavior

Rules answer questions such as:

- Does Invoice Create mean “start picking” for this customer?
- Should an accepted Estimate light bins?
- Should receiving use the inbound target columns?
- Should one transaction make direct commands or a structured Voodoo Order?
- What text, color, sound, duration, barcode, and nonce should appear?

Only `invoice_created_direct` is enabled by default. Other rules are recipes to
copy, rename, simplify, and preview before enabling.

YAML indentation is meaningful. Use spaces, not tabs, and keep list items aligned.
Booleans are unquoted `true` and `false`; the loader rejects a quoted `"false"`
with a focused error instead of guessing what the author meant.

Read [Workflow recipes](../docs/WORKFLOWS.md) for every key, template value,
action mode, and copy-and-adapt walkthrough.

## `item_locations.csv`: physical assignment

The CSV bridges QBO's accounting Item identity to:

- an exact Voodoo `device_id` **or** a Voodoo Location Alias;
- a human-readable bin and warehouse;
- optional receiving target/bin fields; and
- an optional barcode.

The sample rows are fictional. Replace them with sandbox/non-production values.
Use QBO Item ID as the preferred identity, then realm-specific rows when different
companies need different physical assignments.

Exactly one outbound target must resolve. Receiving fallbacks have an important
edge case when changing from device target to alias target (or the reverse), so
follow the examples in [Item mapping](../docs/ITEM_MAPPING.md).

CSV values containing commas must be surrounded by double quotes. Keep the
header row and UTF-8 text.

## The safest edit loop

1. Copy the file before a larger experiment or work in version control.
2. Change one rule or row.
3. Keep the rule available for `Manual` preview and `DRY_RUN=true`.
4. Run:

   ```bash
   voodoo-qbo --env-file .env map \
     --entity Invoice \
     --rule invoice_created_direct \
     --realm SAMPLE_REALM \
     examples/qbo/invoice.json
   ```

5. Inspect target, display values, quantity, nonce, and skipped lines.
6. Repeat until the normalized output is correct.
7. Restart a running service because configuration is loaded at startup.
8. Test a real QBO sandbox entity while still in dry-run mode.
9. Commission one test device before widening the map/rule.

The CLI preview does not contact QBO or Voodoo. A failed preview is safe feedback:
correct the named setting and rerun it.

## Use another file location

You can keep customer configuration outside the source/deployment tree:

```env
QBO_RULES_FILE=/path/to/customer/qbo_rules.yaml
QBO_ITEM_MAP_FILE=/path/to/customer/item_locations.csv
```

This is useful when a configuration-management system owns those files or when
application upgrades use `rsync --delete`. Give the service read permission, keep
write permission limited to the configuration owner, and update backup/change
review procedures.

## Validate structure

```bash
python scripts/validate_examples.py
pytest -q tests/test_item_map_rules.py tests/test_transactions.py
```

Structure validation cannot determine whether a real bin or device assignment is
operationally correct. Always compare the dry-run output with a customer-approved
map.

## When configuration is no longer enough

Configuration is deliberately simple. Python is a better extension point when a
customer needs:

- multi-bin allocation, FIFO/FEFO, lots, serials, or replenishment priorities;
- a live WMS/database/API location resolver;
- unit-of-measure conversion;
- a new QBO entity shape or action mode;
- a condition beyond statuses/custom fields; or
- dynamic display/business logic that cannot be expressed safely as templates.

The [code tour](../docs/CODE_TOUR.md) identifies the focused interface to replace.
For example, a database-backed resolver can preserve `ItemLocationMap.resolve()`
so the rest of the mapping flow remains unchanged.
