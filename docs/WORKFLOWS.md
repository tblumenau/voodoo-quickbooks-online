# Workflow recipes: choose what QBO should make happen

A workflow rule is an editable recipe. It says:

```text
when this QBO object changes in this way
        -> use these item locations
        -> build this kind of Voodoo action
        -> show this text/color/timing
```

The recipes live in [`config/qbo_rules.yaml`](../config/qbo_rules.yaml). Only the
direct Invoice recipe is enabled by default. The others are ready-to-adapt
examples, not assumptions about every customer's business process.

This is one of the easiest places to customize the integration. Choosing a
different supplied trigger, moving text to another display line, changing a
color, or setting a threshold normally needs only a small YAML edit and an
offline preview.

## Start with the business signal

The most important setting is not a color or field name. It is the event that
really means “physical work is ready.”

| Candidate signal | Often fits | Question to answer with the customer |
|---|---|---|
| Invoice created | Pick/ship after invoicing | Is the Invoice created before the warehouse should act, or after shipment? |
| Sales Receipt created | Counter sale or immediate fulfillment | Does creating the receipt reliably mean stock should now be picked? |
| Estimate accepted | Optional pre-pick | Which exact sandbox status means approved and operationally ready? |
| Purchase Order created/updated | Receiving guidance demonstration | What separate evidence means goods have actually arrived? |
| Item updated at/below reorder point | Visual low-stock exception | Should every low Item update alert, or only the first threshold crossing? |
| Middleware calls `/v1/commands` | WMS already allocates the bin | Does another system already know the exact physical target? |

A different trigger is a normal adaptation. The service is designed so that the
customer's real business signal can be made explicit instead of buried in
Python.

## The safe rule-editing loop

1. Keep `DRY_RUN=true`.
2. Copy the closest rule or edit one small field.
3. Keep `Manual` in `operations` while previewing.
4. Set the chosen rule to the unquoted YAML boolean `enabled: true`.
5. Run a saved entity through the named rule.
6. Inspect mode, target, text, quantity, skipped lines, and nonce.
7. Add or update a focused automated test.
8. Restart the service because rules load at startup.
9. Exercise a real QBO sandbox event before using one test device.

Example preview:

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

The named rule must be enabled and must accept operation `Manual`. Mapping is
offline: the command reads a JSON file and does not contact QBO or Voodoo.

## YAML basics for this file

YAML uses indentation to show which settings belong together:

```yaml
rules:
  - name: customer_invoice_pick
    enabled: true
    entity: Invoice
    operations: [Create, Manual]
    action: direct
    direction: outbound
    color: g
    command:
      line1: "{sku}  x{qty}"
      line2: "{warehouse}:{bin}"
```

Practical rules:

- Use spaces, not tabs. Two spaces per level matches the supplied file.
- A line beginning with `#` is a comment.
- Write booleans without quotes: `true`, not `"true"`; `false`, not `"false"`.
  The loader rejects a quoted boolean with a focused error instead of guessing.
- Quote display templates containing braces, colons, or other punctuation.
- Names must be nonempty and unique.
- Make one small change at a time and preview it. Unknown template placeholders
  become blank, which is convenient for optional values but can hide a typo.

## Anatomy of a rule

```yaml
- name: invoice_created_direct       # Stable name used by CLI/API previews
  enabled: true                      # Whether automatic/named matching may use it
  entity: Invoice                    # QBO object type
  operations: [Create, Manual]       # Change types accepted by the rule
  action: direct                     # direct, order, order_actions, or low_stock
  direction: outbound                # outbound or inbound location columns
  on_unmapped: skip                  # skip or error
  seconds: 120                       # Rule override of a shared default
  color: g
  sound: none
  send_quantity: true
  command:
    command: flash
    line1: "{sku}  x{qty}"
    line2: "{warehouse}:{bin}"
    nonce: "qbo:{realm_id}:Invoice:{entity_id}:line:{line_id}:sync:{sync_token}"
```

### Selection settings

| Setting | Meaning |
|---|---|
| `name` | Unique identifier used in CLI/API requests and audit output |
| `enabled` | Disabled rules never match, including a named offline preview |
| `entity` | QBO entity type; supported client types include Invoice, SalesReceipt, Estimate, PurchaseOrder, Item, Bill, and Purchase |
| `operations` | QBO change types such as `Create`, `Update`, `Delete`, `Void`, `Manual`, or `Any` |
| `statuses` | Optional case-insensitive allowlist matched against `TxnStatus` or `Status` |
| `custom_field` | Optional named custom-field gate described below |

`Manual` is generated by explicit preview/manual processing rather than an
Intuit webhook. Keeping it on a rule makes safe, targeted testing easy.

Several enabled rules may match one event. The worker executes every match in
file order. This is useful when two effects are intentional, but it also means
Invoice direct mode and Invoice Order mode should not both be enabled by accident.

### Action settings

| `action` | What the mapper returns |
|---|---|
| `direct` | One independent device/alias command for each mapped positive-quantity item line |
| `order` | One Voodoo Order containing all selected items |
| `order_actions` | Launch, abort, or delete an existing stable Order |
| `low_stock` | One Item alert when `QtyOnHand` is at or below the chosen threshold |

`direction: outbound` uses normal CSV targets. `direction: inbound` uses
`receive_*` values with fallback as explained in [Item mapping](ITEM_MAPPING.md).

### Shared defaults and rule overrides

The top-level `defaults` block supplies common values:

```yaml
defaults:
  seconds: 120
  color: g
  sound: none
  send_quantity: true
  on_unmapped: skip
```

A same-named value on one rule replaces that default. For example, the Sales
Receipt recipe sets `color: b` without affecting Invoice commands.

The merge is shallow. Keep a rule's complete `command` mapping together rather
than expecting nested command fields from another block to merge into it.

## Display templates

Text in braces is replaced by a value from the QBO transaction, its current
line, or the selected item-map row.

### Transaction-wide values

| Placeholder | Meaning |
|---|---|
| `{realm_id}` | QBO company realm ID |
| `{entity_type}` | Canonical type such as `Invoice` |
| `{entity_id}` | Stable QBO entity ID |
| `{doc_number}` | Visible `DocNumber`, falling back to entity ID |
| `{txn_date}` | QBO transaction date when supplied |
| `{customer}` | Customer reference name/value |
| `{vendor}` | Vendor reference name/value |
| `{operation}` | `Create`, `Update`, `Manual`, and so on |
| `{event_id}` | Internal/webhook event identity when available |
| `{sync_token}` | QBO entity version token |

### Line and location values

| Placeholder | Meaning |
|---|---|
| `{line_index}` | Zero-based position among supported item lines |
| `{line_id}` | QBO line ID, or the normalized index when absent |
| `{item_id}` | QBO `ItemRef.value` |
| `{item_name}` | QBO Item reference/name |
| `{sku}` | Loaded line SKU when a custom `item_loader` is wired; otherwise mapped CSV SKU, then item name/ID. The default transaction wiring does not make the extra Item read. |
| `{description}` | QBO line description |
| `{qty}` / `{quantity}` | Exact non-scientific quantity text |
| `{unit_price}` | QBO unit price when present |
| `{item_type}` | QBO item type when loaded from the API |
| `{device_id}` | Resolved fixed device, if used |
| `{location}` | Resolved Location Alias, if used |
| `{bin}` | Selected outbound or receiving display bin |
| `{warehouse}` | Customer warehouse label |
| `{barcode}` | Mapping barcode/UPC |
| `{mapped_sku}` | SKU written in the CSV |
| `{mapped_item_name}` | Item name written in the CSV |

Supported direct command templates are `command`, `line1` through `line5`,
`barcode`, `qrcode`, `arrow`, `icon`, and `nonce`. `color` and `sound` are
rule-level fields that may use template values. `seconds` is a rule-level whole
number in the current mapper rather than a template.

When `send_quantity: true`, an exact whole-number QBO quantity is sent as the
device `quantity`. A fractional quantity can still appear in `{qty}` display
text, but it is not silently rounded into an integer device quantity.

### A simple text customization

To show the QBO document before the bin:

```yaml
command:
  line1: "INV {doc_number}"
  line2: "{sku} x{qty}"
  line3: "GO TO {warehouse}:{bin}"
```

That is the complete code change: edit YAML, preview, restart.

## Optional status and custom-field filters

### Status filter

```yaml
statuses: [Accepted, Closed]
```

Matching ignores letter case. It reads `TxnStatus` first and then `Status`.
Status values and business meaning vary, so inspect the complete entity returned
by the customer's QBO sandbox before enabling automation.

### Custom-field filter

```yaml
custom_field:
  name: Voodoo Ready
  values: ["Yes", "true", "1"]
  missing: deny
```

The mapper reads QBO string, boolean, or numeric custom-field values and compares
them case-insensitively. A field can be identified by its QBO `Name` or
`DefinitionId`.

`missing: deny` is the safe default: an entity without the field does not match.
`missing: allow` permits it and should be an explicit rollout choice. Custom-field
availability differs by QBO product and customer configuration; validate the API
JSON, not only what the QBO screen displays.

## Recipe 1: Invoice creation lights source bins

This is the only enabled default:

```yaml
- name: invoice_created_direct
  enabled: true
  entity: Invoice
  operations: [Create, Manual]
  action: direct
  direction: outbound
  command:
    command: flash
    line1: "{sku}  x{qty}"
    line2: "{warehouse}:{bin}"
    line3: "{description}"
    line4: "INV {doc_number}"
    line5: "{customer}"
    barcode: "{barcode}"
    nonce: "qbo:{realm_id}:Invoice:{entity_id}:line:{line_id}:sync:{sync_token}"
```

Each supported, mapped Invoice item line becomes one command. Description,
subtotal, zero/negative-quantity, and account-based lines do not produce physical
item commands.

Use this recipe only where creating the Invoice is the agreed warehouse release.
If the business invoices after shipping, choose another trigger or let the WMS
call `/v1/commands` when allocation is ready.

The `SyncToken` in the nonce makes the same Invoice version stable while a later
version is distinct. The default operations do not include `Update`, so ordinary
Invoice edits do not relight the pick.

## Recipe 2: Sales Receipt lights fulfillment stock

```yaml
- name: sales_receipt_created_direct
  enabled: false
  entity: SalesReceipt
  operations: [Create, Manual]
  action: direct
  direction: outbound
  color: b
```

This can fit a counter sale or immediate-fulfillment process. To use it:

1. confirm that Sales Receipt creation is the physical release signal;
2. set `enabled: true`;
3. preview `examples/qbo/sales_receipt.json`;
4. subscribe to SalesReceipt notifications in the Intuit app; and
5. create one QBO sandbox Sales Receipt while `DRY_RUN=true`.

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity SalesReceipt --rule sales_receipt_created_direct \
  examples/qbo/sales_receipt.json
```

## Recipe 3: accepted Estimate starts a pre-pick

```yaml
- name: accepted_estimate_direct
  enabled: false
  entity: Estimate
  operations: [Create, Update, Manual]
  action: direct
  direction: outbound
  statuses: [Accepted, Closed]
```

An Estimate is a commercial object, not a universal warehouse release. Treat the
supplied statuses as examples to verify. A customer may instead add a dedicated
custom field:

```yaml
statuses: [Accepted]
custom_field:
  name: Voodoo Ready
  values: ["Yes"]
  missing: deny
```

The supplied rule is disabled by default. Temporarily set
`accepted_estimate_direct` to `enabled: true`, then preview the supplied Estimate:

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Estimate --rule accepted_estimate_direct \
  examples/qbo/estimate.json
```

Next, capture and sanitize the exact sandbox entity for a realistic test. If QBO
does not expose the chosen field/status as expected, adjusting this filter is
usually enough; the direct mapper does not need a rewrite.

## Recipe 4: Purchase Order guides receiving destinations

```yaml
- name: purchase_order_receiving_direct
  enabled: false
  entity: PurchaseOrder
  operations: [Create, Update, Manual]
  action: direct
  direction: inbound
  color: y
```

`direction: inbound` chooses the CSV `receive_*` values. Keep the target kind
consistent as described in [Item mapping](ITEM_MAPPING.md).

The mapper supports QBO `ItemBasedExpenseLineDetail` lines. Account-based expense
lines do not identify an inventory item target and are ignored.

This recipe demonstrates receiving guidance; it does not prove that goods have
arrived and it does not post a QBO receipt. Purchase Order Create/Update can occur
for many administrative reasons. Add a verified status/custom-field gate or use a
receiving system's event when the customer needs a precise arrival signal.

The supplied rule is disabled by default. Temporarily set its `enabled` value to
`true` for this named preview, then choose the intended final value after you
inspect the result:

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity PurchaseOrder --rule purchase_order_receiving_direct \
  examples/qbo/purchase_order.json
```

## Recipe 5: low-stock visual exception

```yaml
- name: inventory_low_stock_alert
  enabled: false
  entity: Item
  operations: [Update, Manual]
  action: low_stock
  direction: outbound
  color: r
  sound: beep
```

Without a rule-level `threshold`, the mapper uses the QBO Item `ReorderPoint`.
The command fires when:

```text
QtyOnHand <= threshold
```

Equality is intentionally alert-worthy. To use one fixed threshold for every
Item handled by this rule, add:

```yaml
threshold: 5
```

The low-stock rule is also disabled by default. Temporarily set its `enabled`
value to `true`, then preview the supplied low-stock Item:

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Item --rule inventory_low_stock_alert \
  examples/qbo/item_low_stock.json
```

Each new Item `SyncToken` produces a distinct nonce. Consequently, unrelated
Item updates can alert again while stock remains at or below the threshold. The
sample does not remember “already alerted while low.” If the requirement is
exactly one alert per downward threshold crossing, add a small stateful alert
table/process and define how restocking resets it.

## Recipe 6: one Invoice becomes one Voodoo Order

Order mode is useful when item, shipment, and Order lifecycle feedback adds
value:

```yaml
- name: invoice_to_voodoo_order
  enabled: false
  entity: Invoice
  operations: [Create, Update, Manual]
  action: order
  direction: outbound
  on_unmapped: error
  replace_existing: true
  launch: false
  order_number: "QBO-{realm_id}-INV-{entity_id}"
  shipment_number: "{doc_number}"
```

For most Invoice implementations, disable `invoice_created_direct` before
enabling this rule. Otherwise the same event creates independent lights and an
Order.

The generated order number uses stable QBO identity:

```text
QBO-{realm_id}-INV-{entity_id}
```

The visible `DocNumber` may change, but the QBO entity ID remains stable. An
Invoice `Update` therefore targets the same Voodoo Order. With
`replace_existing: true`, the client deletes that Order if present and then
creates its current representation. With `launch: true`, it launches after
creation.

Order safety differences:

- `on_unmapped: error` prevents an accidentally incomplete Order;
- every `ordered_quantity` must be a whole number; no rounding is performed;
- `replace_existing` can discard existing remote Order state, so test update
  behavior with non-production Orders; and
- Order operations do not have the same per-command child ledger as direct
  commands, so investigate an uncertain remote outcome before manual replay.

Optional customer fields can be added to each Order item without Python:

```yaml
order_item:
  customer_document: "{doc_number}"
  source_bin: "{bin}"
```

The configured keys are inserted into each item after template rendering. Verify
that the Voodoo Orders API accepts the chosen attributes.

## Recipe 7: void/delete cleans up the matching Order

```yaml
- name: invoice_void_delete_voodoo_order
  enabled: false
  entity: Invoice
  operations: [Void, Delete]
  action: order_actions
  order_number: "QBO-{realm_id}-INV-{entity_id}"
  actions: [abort, delete]
```

This companion derives the same stable order number and runs actions in the
listed order. Supported actions are `launch`, `abort`, and `delete`.

Void/Delete notifications may refer to an entity that can no longer be fetched.
The worker can execute cleanup-only rules from the notification identity. Observe
real sandbox notification operations before enabling this lifecycle automation.

## Recipe 8: customer middleware calls `/v1/commands`

When a WMS or inventory service already knows the allocated bin/device, it can
bypass QBO transaction mapping:

```text
allocation system -> POST /v1/commands -> Voodoo
```

This is often the smallest correct path for multi-bin, lot/serial, FIFO/FEFO, or
replenishment-aware work. QBO remains the accounting record; the operational
system remains the allocation authority.

The caller supplies normalized commands and an idempotency key. See
[Adapter API](API.md) for request examples.

## Adding a customer-specific rule

Copying an existing rule is safer than changing a shared example beyond
recognition.

### Example: a customer-approved Invoice pre-pick

```yaml
- name: customer_a_invoice_ready
  enabled: true
  entity: Invoice
  operations: [Create, Update, Manual]
  action: direct
  direction: outbound
  statuses: [Open]
  custom_field:
    name: Voodoo Ready
    values: ["Yes"]
    missing: deny
  on_unmapped: error
  color: b
  seconds: 90
  command:
    command: flash
    line1: "PICK {sku} x{qty}"
    line2: "{warehouse}:{bin}"
    line3: "INV {doc_number}"
    line4: "{customer}"
    barcode: "{barcode}"
    nonce: "qbo:{realm_id}:Invoice:{entity_id}:line:{line_id}:sync:{sync_token}"
```

Then:

1. preview a sanitized entity where the field is present and allowed;
2. preview one where it is absent and confirm the rule does not match;
3. add mapping tests for mapped and unmapped lines;
4. check that no other enabled Invoice rule overlaps unintentionally;
5. subscribe only to the operations/entities the design needs; and
6. commission in dry run before one device.

Record in comments which customer business decision and sanitized payload the
rule came from. That context makes future changes easier than reverse-engineering
why a status was chosen.

## Operations, webhook, and CDC details

Webhook operations are normalized to title case. A rule can use `Any`, but an
explicit list is easier to reason about and usually safer.

Subscribe only to QBO entities used by enabled rules. Disabling a rule does not
change the Intuit subscription automatically, and enabling one does not subscribe
for you.

Change Data Capture processing in this sample enqueues nondeleted records as
`Update` and deleted records as `Delete`. It does not infer that a returned
record was originally created. Therefore the default Create-only direct Invoice
rule will not recover a missed creation through CDC. Adding `Update` can cause
later Invoice versions to light, so choose that behavior explicitly rather than
treating it as a generic recovery switch.

## Validate and reload

After editing YAML:

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Invoice --rule invoice_created_direct \
  examples/qbo/invoice.json
python scripts/validate_examples.py
python scripts/check_markdown_links.py
```

Restart a local process with `Ctrl+C` followed by `python server.py`, or restart
the supplied service:

```bash
sudo systemctl restart voodoo-qbo
sudo systemctl status voodoo-qbo --no-pager
```

If the preview says the selected rule is disabled or did not match, check
`enabled`, entity, `Manual`, statuses, and custom fields in that order. If lines
are unmapped, use [Item mapping](ITEM_MAPPING.md). These are usually small,
visible configuration corrections.
