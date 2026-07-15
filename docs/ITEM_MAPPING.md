# Item, bin, and device mapping

QuickBooks Online knows that an Invoice line refers to Item `101`. The warehouse
knows that Item `101` is picked from bin `A-01-01`. Voodoo knows the device or
Location Alias that should light there. The item map joins those three facts:

```text
QBO item identity -> physical warehouse/bin -> Voodoo target
```

In this starter, that bridge is the customer-owned CSV file
[`config/item_locations.csv`](../config/item_locations.csv). It is intentionally
easy to inspect, edit in a text editor or spreadsheet, export from another
system, and replace later with a database or API.

Most customer location changes require one CSV edit, one offline preview, and a
service restart. No Python change is needed.

## Terms used in this guide

| Term | Meaning here |
|---|---|
| QBO Item ID | Intuit's stable identifier for an item, such as `101`. It is preferred over a display name. |
| SKU | A customer-facing stock code. It is useful when an Item ID is unavailable. |
| Realm ID | Intuit's stable identifier for one QBO company. |
| Bin | Human-readable physical location shown to an operator. It does not select a Voodoo target by itself. |
| Device ID | One exact Voodoo device. |
| Location Alias | A Voodoo-managed logical location that can point to a device without hard-coding that device ID here. |
| Outbound | Picking or other work taking stock from its normal source location. |
| Inbound | Receiving or putaway work, optionally using a different target/bin. |

## Start with the supplied rows

The sample begins like this:

```csv
realm_id,item_id,sku,item_name,device_id,location,bin,warehouse,receive_device_id,receive_location,receive_bin,barcode,enabled
*,101,VR-WIDGET-A,Widget A,DEMO-DEVICE-001,,A-01-01,MAIN,RECEIVE-001,,RECEIVING,012345678901,true
*,102,VR-WIDGET-B,Widget B,,PICK-B-02-03,B-02-03,MAIN,,RECEIVE-B,STAGE-B,012345678902,true
```

Read the first data row as:

> In every QBO realm (`*`), Item ID `101` is normally picked from bin
> `A-01-01` in warehouse `MAIN` using device `DEMO-DEVICE-001`. For an inbound
> rule, use device `RECEIVE-001` and display receiving bin `RECEIVING`.

The second row uses Voodoo Location Aliases instead of fixed device IDs. It uses
`PICK-B-02-03` outbound and `RECEIVE-B` inbound.

The identifiers are synthetic. Replace them with customer-approved sandbox or
test values before any live command.

## Your first safe mapping change

1. Copy `.env.example` to `.env` and keep `DRY_RUN=true`.
2. Choose one synthetic QBO entity from `examples/qbo/`.
3. Find its item reference. The Invoice example includes Item IDs matching the
   demonstration CSV.
4. Change one target or display bin in the CSV.
5. Run the offline preview below.
6. Confirm that the changed target appears in the printed command.
7. Change it back or continue adapting the row; previews are repeatable.

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

This command does not call QBO, Voodoo, or the local web service. A successful
result includes:

```json
{
  "mode": "direct",
  "rule": "invoice_created_direct",
  "commands": [
    {
      "device_id": "DEMO-DEVICE-001",
      "line2": "MAIN:A-01-01"
    }
  ]
}
```

The actual result contains more command fields and may contain several commands.
Focus first on `device_id` or `location`, then `line1` through `line5`, quantity,
barcode, and nonce.

## Column reference

Keep the header names exactly as supplied. Cells are trimmed when loaded.

| Column | Required? | Meaning |
|---|---:|---|
| `realm_id` | Recommended | Exact QBO company realm ID, or `*`/blank for every company |
| `item_id` | One identity required | QBO Item ID; strongest and preferred match key |
| `sku` | One identity required | SKU identity supported by the resolver and available for Item/low-stock entities; see the transaction caveat below |
| `item_name` | One identity required | QBO item-name fallback; least stable identity |
| `device_id` | One outbound target | Exact Voodoo device for outbound work |
| `location` | One outbound target | Voodoo Location Alias for outbound work |
| `bin` | Optional | Human-readable outbound/source bin available to display templates |
| `warehouse` | Optional | Human-readable site or warehouse label |
| `receive_device_id` | Optional | Inbound device override for a row that uses device targets |
| `receive_location` | Optional | Inbound alias override for a row that uses alias targets |
| `receive_bin` | Optional | Inbound/putaway display-bin override |
| `barcode` | Optional | Barcode/UPC made available to command and Order output |
| `enabled` | Optional | `true` keeps the row eligible; use `false` to disable it |

At least one of `item_id`, `sku`, or `item_name` must be present on every row,
including a disabled row. Supplying all three is useful: the Item ID wins when
available, and the other values make the file understandable to people.

### Important SKU caveat for transaction lines

`ItemLocationMap` can rank Item ID, SKU, and item name, but it can only compare
values the mapper actually supplies. In the current default application and
offline CLI wiring, Invoice, Sales Receipt, Estimate, and Purchase Order lines
supply their `ItemRef` ID and name; the mapper does **not** make an extra QBO
Item API request to hydrate the line's SKU. A SKU-only CSV row therefore does
not match a normal transaction line by default. QBO Item entities used by the
low-stock rule do contain `Sku`, so SKU matching is available there.

For transaction workflows, keep the stable `item_id` on each CSV row whenever
possible. The CSV `sku` remains useful for readable output even when the row was
matched by ID. If a customer truly requires SKU-only transaction matching, the
small extension point already exists: construct `TransactionMapper` with an
`item_loader` that calls `QBOClient.get_item`, decide whether that extra API read
belongs in offline/manual paths as well as the worker, and add caching/error
tests before relying on it.

Use ordinary `true` and `false` for `enabled`. The loader also recognizes common
truthy spellings, but consistent boolean text makes spreadsheet reviews clearer.

## Exactly one Voodoo target

Every resolved direction needs exactly one target:

```text
device_id XOR location
```

That means:

- set `device_id` and leave `location` blank; or
- set `location` and leave `device_id` blank.

Setting both is ambiguous. Leaving both blank gives the service nowhere to send
the command. The mapper raises a focused error before any physical request.

### Fixed device example

```csv
*,101,VR-WIDGET-A,Widget A,DEVICE-A,,A-01-01,MAIN,DEVICE-RECEIVE-A,,RECEIVING,012345678901,true
```

Use fixed IDs when the physical assignment is stable and the mapping source owns
the precise device relationship.

### Location Alias example

```csv
*,102,VR-WIDGET-B,Widget B,,PICK-B,B-02-03,MAIN,,RECEIVE-B,STAGE-B,012345678902,true
```

Use aliases when the assignment is managed in Voodoo. Alias commands go to the
plural Voodoo `/devices/` endpoint with the alias in the request body.

## Receiving fields and the target-kind edge case

For an inbound rule, each receiving field independently falls back to its
outbound counterpart:

```text
receive_device_id -> device_id when blank
receive_location  -> location when blank
receive_bin       -> bin when blank
```

This makes same-kind overrides pleasantly small:

- outbound `device_id` plus inbound `receive_device_id`; or
- outbound `location` plus inbound `receive_location`.

There is one important boundary in the current resolver: do not switch target
kind on the same item by setting an outbound `device_id` and only an inbound
`receive_location`. The blank `receive_device_id` falls back to the outbound
device, so inbound resolution sees both a device and an alias and stops with an
ambiguity error. The inverse combination has the same problem.

If a customer must use a fixed device outbound and an alias inbound for the same
item, adapt `ItemLocationMap.resolve()` so the receiving target is chosen as an
explicit pair. Adding a second tied CSV row does not select by direction; row
selection happens before direction-specific fields are applied.

The safe default is to keep one target kind per item row.

## How matching chooses a row

Transactions usually provide several possible identities. The resolver scores
them in this order:

1. exact realm ID + Item ID
2. wildcard realm + Item ID
3. exact realm + SKU
4. wildcard realm + SKU
5. exact realm + item name
6. wildcard realm + item name

Item identity comparisons ignore letter case and surrounding whitespace. Exact
realm matching uses the realm value as supplied, so copy the realm ID exactly.

If two rows have the same score, the first row in the CSV wins. This keeps the
result deterministic, but duplicate identities should still be treated as a
configuration problem: a future reordering could silently select the other row.

### A useful wildcard-plus-override pattern

Start with a default shared row:

```csv
*,101,VR-WIDGET-A,Widget A,DEFAULT-DEVICE,,A-01-01,MAIN,,,,012345678901,true
```

Then place a company-specific row **before or after it** with the exact realm:

```csv
123456789012345,101,VR-WIDGET-A,Widget A,COMPANY-A-DEVICE,,A-09-01,EAST,,,,012345678901,true
```

Exact-realm Item ID outranks wildcard Item ID regardless of row order. Other
companies continue using the wildcard row.

This is an easy way to connect several QBO companies while sharing most of the
catalog.

## CSV editing basics

A CSV row is one logical record and commas separate columns. When a value itself
contains a comma, quote it:

```csv
*,210,PART-210,"Bracket, Large",DEVICE-210,,D-01,MAIN,,,,,true
```

Spreadsheet applications can add formatting or change long numeric-looking
values. Treat IDs and barcodes as text, preserve the header, save as UTF-8 CSV,
and inspect the resulting diff before deployment.

The loader accepts ordinary UTF-8 and spreadsheet exports with a UTF-8 byte-order
mark. It does not interpret formulas; export their final values.

Useful review questions:

- Does each row have an Item ID whenever possible?
- Does each direction resolve exactly one target?
- Are production realm and device IDs absent from commits?
- Are duplicate Item IDs intentional and separated by realm?
- Is `enabled` explicitly `true` or `false`?
- Does the physical bin text match what an operator recognizes?

## Unmapped lines

An *unmapped line* is a QBO item line for which no enabled CSV row matches. What
happens next comes from the rule:

- the default direct rule uses `on_unmapped: skip`; mapped lines proceed and the
  result reports skipped line IDs;
- the sample Order rule uses `on_unmapped: error`; no incomplete Voodoo Order is
  created.

A direct preview in which every line is unmapped returns an `ignored` result:

```json
{
  "mode": "ignored",
  "reason": "all transaction lines were unmapped"
}
```

That is configuration feedback, not a dead end. Compare the entity's
`ItemRef.value` with `item_id` first, then check realm, `enabled`, SKU, and name.

## Multiple bins for one SKU

The CSV selects one target for one item and realm. It is a lookup, not stock
allocation.

The sample does not decide among several bins based on available quantity, lot,
serial number, expiry, replenishment priority, FIFO, or FEFO. Those are WMS or
inventory-allocation decisions.

When another system already knows the selected bin, the smallest design is:

```text
WMS/inventory service allocates -> middleware calls POST /v1/commands
```

QBO can remain the accounting source without being forced into a bin-allocation
role.

For a larger integrated lookup, replace `ItemLocationMap` with a resolver that
returns the same `ResolvedLocation` information:

```text
device_id or location
bin
warehouse
barcode
mapped SKU/name
source/audit identifier
```

The transaction mapper and API do not need to change simply because the lookup
moves from CSV to a database or customer API.

## Common customization recipes

### Move an item to a new fixed device

Change `device_id`, keep `location` blank, preview, and restart.

### Move an item to a Location Alias

Clear `device_id`, set `location`, preview, and confirm the dry-run URL ends in
`/devices/`.

### Give one QBO company a different warehouse

Add an exact-realm row with the same Item ID and its own target/bin/warehouse.
The exact realm outranks the wildcard row.

### Temporarily remove an item from automation

Set `enabled=false`. Keep its identity fields so the row remains understandable
and can be safely restored.

### Change receiving without changing picking

Keep the same target kind and fill the matching `receive_*` target plus
`receive_bin`. The supplied receiving rule is disabled by default, and a named
offline preview can select only an enabled rule. Temporarily set
`purchase_order_receiving_direct` to `enabled: true`, then preview it explicitly:

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity PurchaseOrder \
  --rule purchase_order_receiving_direct \
  examples/qbo/purchase_order.json
```

After the preview, make the intended final enabled state explicit. Leaving the
rule disabled is perfectly reasonable until the customer's real receiving
signal has been confirmed.

## Reload and validate changes

The running process loads the CSV once at startup. After a successful preview:

```bash
python scripts/validate_examples.py
sudo systemctl restart voodoo-qbo
sudo systemctl status voodoo-qbo --no-pager
```

For a local process, stop it with `Ctrl+C` and run `python server.py` again.

Keep `DRY_RUN=true` through the local and QBO-sandbox stages. Once every command
shows the intended target and text, test one non-production device. The mapping
is designed to make later layout changes just as small and reviewable.

Next, use [Workflow recipes](WORKFLOWS.md) to decide which QBO change should use
these locations, or [Configuration](CONFIGURATION.md) for all runtime settings.
