# Architecture: how the pieces work together

This adapter is a small translator with safety rails. QuickBooks Online (QBO)
knows about accounting transactions and inventory items. Voodoo knows how to
guide physical work on devices. The adapter connects those two views without
pretending QBO contains warehouse bin assignments that it does not have.

You do not need to understand every module before changing the integration.
Most customer adaptations stay in two approachable files:

- `config/item_locations.csv` says where each item lives and which Voodoo target
  should respond.
- `config/qbo_rules.yaml` says which QBO change matters and what the operator
  should see.

The Python service supplies the repeatable backend work around those edits:
authentication, webhook verification, entity retrieval, validation, duplicate
protection, retries, audit history, and optional callbacks.

## A one-minute mental model

Think of the service as four roles:

| Role | Project component | Plain-language job |
|---|---|---|
| Door attendant | FastAPI routes and authentication | Accept only the intended requests and reject malformed or oversized ones |
| Translator | Rules, item map, and `TransactionMapper` | Turn QBO fields into a stable Voodoo command or Order |
| Work ledger | SQLite `EventStore` | Remember OAuth connections, queued jobs, attempts, results, and duplicate keys |
| Courier | QBO, Voodoo, and feedback clients | Make authenticated HTTP requests to the external systems |

The normal production path looks like this:

```text
QBO transaction changes
        |
        | Intuit sends a small signed notification
        v
POST /v1/qbo/webhooks
        |
        | verify signature, allow realm, save a SQLite job, return HTTP 200
        v
background worker
        |
        | use stored OAuth tokens to fetch the complete current QBO entity
        v
rules + item_locations.csv
        |
        | build direct commands, one Voodoo Order, or lifecycle actions
        v
Voodoo API
        |
        | optional later device/Order callback
        v
GET or POST /v1/callbacks/voodoo
        |
        +--> local audit history
        +--> optional customer middleware through FEEDBACK_URL
```

Each arrow is a boundary you can test separately. For example, an offline map
preview tests the translator without starting the HTTP service or contacting an
external system.

## Three ways to exercise the architecture

### 1. Offline mapping preview

```text
saved QBO JSON -> rules + item map -> printed normalized result
```

This is the safest first test. It does not use OAuth, a webhook, QBO, Voodoo, or
the local API.

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Invoice --rule invoice_created_direct \
  examples/qbo/invoice.json
```

Use it after every small rule or CSV change.

### 2. Local API in dry-run mode

```text
curl -> local FastAPI route -> mapping/execution -> simulated Voodoo response
```

With `DRY_RUN=true`, the Voodoo client returns the method, URL, and JSON it would
send. This exercises HTTP validation, authentication, SQLite, and Voodoo request
construction without operating a device.

Dry run is specific to Voodoo calls. It does not suppress QBO API reads, OAuth
token exchange, or an enabled `FEEDBACK_URL`.

### 3. QBO webhook integration

```text
Intuit -> public HTTPS route -> SQLite queue -> QBO GET -> mapper -> Voodoo
```

This is the complete asynchronous path. Commission it in a QBO sandbox with
`DRY_RUN=true` before allowing one test device.

## The webhook journey, step by step

### Step 1: receive and verify

Intuit sends a notification to `/v1/qbo/webhooks`. The route reads the exact raw
request bytes and verifies the `intuit-signature` HMAC when signature validation
is required. It must verify before reformatting the JSON because even harmless
whitespace changes produce a different signature.

The webhook route does not use the administrative API key. Its trust boundary is
the separate Intuit verifier token.

### Step 2: normalize the notification

The parser accepts the supported CloudEvents array or legacy notification shape
and reduces each change to a small internal record:

```text
event key + realm ID + entity type + entity ID + operation + event time
```

The *realm ID* identifies the QBO company. When `QBO_ALLOWED_REALMS` is set, an
otherwise valid event for a different realm is counted as discarded and is not
queued.

### Step 3: save first, acknowledge second

Each recognized change is inserted into the `qbo_jobs` SQLite table before the
route returns HTTP `200`. The route does not wait for QBO or Voodoo. This keeps
Intuit's acknowledgement path short and preserves pending work across an
ordinary clean restart.

An event key is unique in the queue. If Intuit repeats the same notification,
the response counts it as a duplicate instead of inserting a second job.

### Step 4: choose work worth fetching

The in-process background worker claims one due job. Before calling QBO, it asks
whether any enabled rule could match that entity type and operation. Unsupported
entities and changes with no possible rule are completed as ignored; they do not
spend an external QBO request.

### Step 5: fetch the complete current entity

A webhook says *what changed*; it is not the complete Invoice, Sales Receipt,
Estimate, Purchase Order, or Item. The worker uses the connected realm's OAuth
token to retrieve the latest entity from the QBO Accounting API.

Fetching current state has a useful convergence property: a delayed webhook is
evaluated against the current QBO object rather than a partial notification.
The trade-off is equally important: this sample does not preserve every
intermediate entity version. A workflow that must process every status transition
needs an operational event source designed for that requirement.

Delete and Void cleanup rules are a special case. When every potential rule is
an Order lifecycle action, the worker can derive the stable Voodoo order number
from the notification's entity ID without fetching a now-missing QBO object.

### Step 6: evaluate rules and map item lines

The rule set checks the entity, operation, status, and optional custom-field
condition. `TransactionMapper` then extracts supported QBO item lines and asks
`ItemLocationMap` to resolve each line by realm and the identities available on
that normalized line.

The resolver itself ranks Item ID, then SKU, then item name. The default
transaction wiring supplies the QBO `ItemRef` ID and name but does not perform an
extra Item API read to hydrate SKU. Low-stock Item entities do supply their SKU.
An optional `TransactionMapper.item_loader` seam supports SKU hydration when a
customer needs it; wiring that seam also means deciding which paths may make the
additional QBO request. The [item-mapping guide](ITEM_MAPPING.md) gives the
practical default and extension choices.

The result is one of four normalized modes:

| Mode | Result |
|---|---|
| `direct` | One independent Voodoo device or Location Alias command per mapped line |
| `order` | One Voodoo Order containing mapped items and a shipment |
| `order_actions` | Launch, abort, or delete a known Voodoo Order |
| `ignored` | No physical action, with a reason such as all lines being unmapped |

The mapper is deliberately independent of FastAPI. The same mapping logic is
used by webhooks, manual routes, and the offline CLI.

### Step 7: call Voodoo or return a dry-run request

Direct commands use `/device/{id}/` for a fixed device and `/devices/` for a
Location Alias. Order mode can delete/replace, create, and optionally launch a
Voodoo Order.

When `DRY_RUN=true`, this stage returns the exact planned call instead. That
makes target, text, color, quantity, barcode, and nonce easy to review.

### Step 8: record the outcome

The job is marked succeeded with its structured result, or scheduled for
exponential retry with its latest error. Terminal failures remain visible in
`/v1/qbo/jobs/recent` so an operator can fix the cause and make a deliberate
recovery choice.

## Why item locations live outside QBO

QBO inventory items provide accounting-oriented identity and quantity fields.
They are not a general-purpose bin master or allocation engine. Physical source
bins, receiving destinations, Voodoo device IDs, and Location Aliases are
deployment data owned by the warehouse.

The CSV bridge makes that relationship visible:

```text
QBO Item 101 -> warehouse MAIN -> bin A-01-01 -> device DEMO-DEVICE-001
```

For a small site, a reviewed CSV is easy to understand and export. For a larger
site, `ItemLocationMap` can be replaced by a database/API-backed resolver while
preserving its `resolve()` boundary. The mapper does not need to know where the
answer came from.

The sample intentionally does not perform multi-bin allocation, lot/serial
selection, replenishment priority, or FIFO/FEFO decisions. Let a WMS or inventory
service make those decisions, then pass the selected Voodoo target through the
normalized `/v1/commands` API.

## Direct commands versus Voodoo Orders

| Question | Direct commands | Voodoo Orders |
|---|---|---|
| Smallest useful workflow? | Yes; each line lights independently | More lifecycle structure |
| Groups several items? | Only through the shared source transaction/audit key | Yes, as Order/shipment/items |
| Quantity requirement here | Display text may be fractional; device `quantity` is sent only when integral | `ordered_quantity` must be an integer |
| Completion feedback | Device acknowledgements | Item, shipment, and Order events |
| Update behavior | A new QBO `SyncToken` creates a new nonce | Sample can replace the stable Order |
| Best first choice | A simple pick/receive light | A workflow that benefits from Order state |

The two modes are alternatives for most Invoice workflows. Enabling both matching
rules intentionally creates both effects.

## Source-of-truth boundaries

Clear ownership makes the integration easier to change:

| Information | Source of truth |
|---|---|
| Invoice, Sales Receipt, Estimate, Purchase Order, Item, and on-hand quantity | QBO |
| Physical bin and Voodoo target assignment | Customer mapping source, CSV in this starter |
| Which business change releases work | Customer decision expressed in YAML rules |
| Device/Order execution and feedback | Voodoo |
| OAuth connections, queued work, duplicate keys, and local audit | Adapter SQLite database |
| Any accounting write-back after a physical event | Customer-approved middleware/design |

The adapter does not automatically update QBO when a worker presses a button.
That is an intentional extension point because physical completion and accounting
mutation are not universally equivalent.

## Delivery and duplicate semantics

Retries are normal in backend integrations: Intuit may repeat a webhook, a
network connection may fail, or a process may restart. This service aims for
**at-least-once attempts with duplicate protection at known boundaries**, not a
universal exactly-once guarantee.

### What is protected

- Webhook event keys prevent the same notification from creating two queue rows.
- Direct child commands have content-sensitive keys. If command 1 succeeds and
  command 2 fails, a retry can reuse command 1's saved result instead of lighting
  it again.
- Normalized API routes use a supplied or derived idempotency key and reject the
  same key with different content.
- Callback event keys include their kind, nonce, and payload digest. Forwarding
  includes the event key in the configured idempotency header.

### Honest failure windows

No local database can atomically commit a transaction inside an unrelated remote
API. If the remote system accepts a request and the process fails before saving
that success, a later attempt may repeat it. Stable Voodoo nonces and feedback
idempotency headers help the receiving systems recognize that situation, but the
customer workflow must still choose safe retry behavior.

Order replace/create actions do not have the same per-command child ledger as
direct lights. Review uncertain Order outcomes before manual replay.

### QBO queue crash boundary

Pending and retry jobs are stored in SQLite and survive a clean stop/restart.
The current sample does **not** reclaim a `qbo_jobs` row left in `processing` if
the process crashes after claiming it. Operators should inspect for that state
after an unclean termination. A production implementation that requires
automatic recovery should add a lease timeout/requeue operation or use a queue
designed for multiple workers and crash recovery.

This limitation is separate from `IDEMPOTENCY_PROCESSING_TIMEOUT_SECONDS`, which
reclaims abandoned generic event claims, not webhook job claims.

## Change Data Capture boundary

QBO Change Data Capture (CDC) can find current entities changed since a chosen
time. In this sample, records processed from CDC are enqueued as:

- `Delete` when QBO marks the record deleted; or
- `Update` for every other returned record.

That means CDC is useful only for rules accepting those operations. The default
`invoice_created_direct` rule accepts `Create` and `Manual`, so CDC does not
automatically recreate a missed Invoice `Create` for that rule. Adding `Update`
would change business behavior and can relight later Invoice versions; make that
choice deliberately and test it in a sandbox.

The adapter also leaves the CDC watermark and schedule to an external operations
system rather than guessing a customer's recovery policy.

## Process and scaling boundaries

The supplied deployment runs:

```text
one Python process
  +-- FastAPI HTTP application
  +-- one background worker thread
  +-- one SQLite database in WAL mode
```

This keeps a small integration approachable. Do not add multiple Uvicorn worker
processes and assume they form a coordinated queue: each process would start its
own background thread and share SQLite without a distributed leasing design.

For higher availability or sustained volume, the natural upgrade is:

```text
several web processes -> PostgreSQL/message broker -> separate worker processes
```

The QBO client, mapping classes, Voodoo client, and job processor are already
separated from route definitions, so that evolution is contained rather than a
complete rewrite.

## Module map

| File | Responsibility | Typical reason to change it |
|---|---|---|
| `voodoo_quickbooks_online/app.py` | Routes, middleware, application wiring, request execution | Add a new API surface or change orchestration |
| `config/qbo_rules.yaml` | Enabled workflows and display templates | Most workflow/display changes |
| `voodoo_quickbooks_online/rules.py` | YAML loading and rule conditions | Add a new kind of reusable condition |
| `config/item_locations.csv` | Customer item/bin/target assignments | Normal warehouse-layout changes |
| `voodoo_quickbooks_online/item_map.py` | CSV validation and match priority | Replace/extend location resolution |
| `voodoo_quickbooks_online/transactions.py` | QBO line extraction and normalized output | Support a new QBO line shape or action |
| `voodoo_quickbooks_online/qbo_webhooks.py` | Signature verification and notification parsing | Support a new verified notification representation |
| `voodoo_quickbooks_online/qbo_oauth.py` | OAuth state, token exchange, encryption, refresh | Change QBO authorization mechanics |
| `voodoo_quickbooks_online/qbo_client.py` | QBO Accounting API reads and CDC | Add a supported QBO entity/read operation |
| `voodoo_quickbooks_online/clients.py` | Voodoo and feedback HTTP calls | Extend a remote API operation |
| `voodoo_quickbooks_online/state.py` | SQLite schema, idempotency, tokens, and queue | Change persistence/recovery behavior |
| `voodoo_quickbooks_online/worker.py` | Claim, fetch, map, execute, and retry jobs | Change worker lifecycle or queue policy |
| `voodoo_quickbooks_online/models.py` | Request and normalized object validation | Change the public/normalized data contract |

## Common changes are intentionally small

| Desired change | Start here | Python usually needed? |
|---|---|---:|
| Put the customer name on another display line | `config/qbo_rules.yaml` | No |
| Change green to blue or flash duration | `config/qbo_rules.yaml` | No |
| Move an item to another bin/device | `config/item_locations.csv` | No |
| Use realm-specific locations for a second company | Add exact-realm CSV rows | No |
| Choose Sales Receipt instead of Invoice | Enable/test the supplied rule | No |
| Forward callbacks to middleware | `.env` feedback settings | No |
| Read an unsupported QBO line type | `transactions.py` plus tests | Yes |
| Allocate one SKU across several bins | WMS/resolver design | Yes |
| Reclaim processing jobs after crashes | Queue/state design | Yes |
| Update accounting after device completion | Customer-approved write-back integration | Yes |

Use [Configuration](CONFIGURATION.md), [Item mapping](ITEM_MAPPING.md), and
[Workflow recipes](WORKFLOWS.md) for the edit-preview-test steps. The boundaries
above are not obstacles; they show exactly where a larger customer requirement
can be added without hiding it inside unrelated code.
