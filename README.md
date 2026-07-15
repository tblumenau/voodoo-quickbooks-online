# Voodoo QuickBooks Online integration starter

> **This repository is beginner-friendly sample integration code.** It shows how
> activity in QuickBooks Online Plus or Advanced can become Voodoo Robotics
> device commands or Voodoo Orders. The parts that normally differ by customer—
> the QuickBooks trigger, item-to-bin relationship, device target, display text,
> color, and workflow—are kept in small configuration files wherever practical.

You do not need a live QuickBooks company, an Intuit developer application, a
Voodoo device, or previous backend experience to explore the project. The
included synthetic data and `DRY_RUN=true` setting let you translate an Invoice
and preview the exact outbound Voodoo requests without contacting either system.

Most customer adaptations begin with three approachable changes:

1. choose which QuickBooks event really means “warehouse work is ready”;
2. replace the sample item, bin, and Voodoo targets in
   `config/item_locations.csv`; and
3. adjust or copy a rule in `config/qbo_rules.yaml`.

A different display line, light color, bin, item, or target usually needs a CSV
or YAML edit rather than a Python rewrite. You can preview each small change in
seconds before starting the web service.

> **Important scope note:** QuickBooks Online is an accounting and inventory
> application, not a bin-level warehouse management system. It can tell this
> adapter that an Invoice, Sales Receipt, Estimate, Purchase Order, or Item
> changed, but it does not provide a universal warehouse allocation or
> item-to-light relationship. This starter makes that customer-owned decision
> explicit instead of inventing undocumented QuickBooks fields.

The primary target is QuickBooks Online Plus or Advanced. The examples are safe,
synthetic starting points, not authoritative copies of every customer's entity
shape, custom fields, accounting process, or warehouse rules.

No Docker configuration is included. Local development uses a Python virtual
environment; the included production example targets Ubuntu with systemd.

## What problem does this solve?

QuickBooks knows that a business transaction exists. Voodoo knows how to show an
instruction on a device. The two systems do not automatically know which
QuickBooks Item belongs to which physical bin or Voodoo target.

This adapter provides that bridge:

```text
QuickBooks change
      -> verify and queue the notification
      -> fetch the complete current entity from QuickBooks
      -> choose an editable workflow rule
      -> find each item's customer-owned bin and Voodoo target
      -> build a device command or Voodoo Order
      -> prevent accidental duplicate work
      -> send to Voodoo, or preview in dry-run mode
      -> record the result for troubleshooting
```

For a simpler design, customer middleware can call the normalized
`/v1/commands` endpoint directly. That is often the best choice when another
system already performs warehouse allocation and knows the exact device or
Location Alias.

## A few terms before you begin

These terms appear throughout the repository. They are less mysterious than
they may sound:

| Term | Plain-language meaning |
|---|---|
| **Adapter** | This Python service. It receives one system's data, reshapes it, and calls another system. |
| **API** | A documented way for programs to send requests to one another. An endpoint is one particular URL and operation. |
| **Entity** | A QuickBooks record type, such as an Invoice, Item, Estimate, or Purchase Order. |
| **Realm ID** | Intuit's stable identifier for one connected QuickBooks company. |
| **Webhook** | A notification sent to this service when a subscribed QuickBooks entity changes. It identifies the entity; it is not the complete current entity. |
| **Rule** | A named YAML recipe that decides which QuickBooks event to handle and which Voodoo action to build. |
| **Item map** | The customer-owned CSV relationship between a QuickBooks Item and a bin plus one Voodoo device or Location Alias. |
| **Dry run** | A safe preview. The adapter returns the Voodoo method, URL, and JSON without making the outbound request. |
| **Idempotency** | Protection against repeating the same physical action when a request or notification is delivered again. |
| **OAuth 2.0** | The authorization flow that lets a user connect a QuickBooks company without giving this service their QuickBooks password. |
| **Callback** | A request Voodoo sends back after a device or Order event. |
| **Nonce** | A stable value sent to Voodoo and returned in a callback so the response can be correlated with the originating work. |
| **CDC** | QuickBooks Change Data Capture, an API for asking which supported records changed after a given time. |
| **SQLite** | A small database stored in local files; this starter does not need a separate database server. |
| **systemd** | The Linux service manager used by the included Ubuntu deployment. |

The [glossary](docs/GLOSSARY.md) defines these and the other backend terms used
by the project. You do not need to learn them all before running the first
example.

## What this repository provides

- OAuth 2.0 connection for one or more QuickBooks companies.
- Encrypted-at-rest storage for QuickBooks access and refresh tokens.
- Default-on HMAC verification of the exact raw Intuit webhook request body.
- Current Intuit CloudEvents-array parsing plus legacy webhook compatibility.
- A durable SQLite webhook queue and a background worker.
- Complete QuickBooks entity retrieval before rule matching and mapping.
- Direct Voodoo commands using either a device ID or a Voodoo Location Alias.
- Optional one-QuickBooks-transaction-to-one-Voodoo-Order mapping.
- Optional launch, abort, and delete actions for Voodoo Orders.
- GET and POST Voodoo callback reception with duplicate protection.
- Optional callback forwarding to a customer API or middleware service.
- QuickBooks CDC retrieval and optional enqueueing of changed records.
- Event, job, token, OAuth-state, retry, and audit storage in SQLite.
- Health, readiness, configuration, connection, job, and event endpoints.
- Dry-run operation, offline mapping previews, automated tests, OpenAPI, and an
  Ubuntu/systemd deployment example.

## Choose the simplest integration path

You do not need every feature for a first implementation. Choose one primary
path and add another only when the business process needs it.

| Path | Best fit | What you customize |
|---|---|---|
| **A. Preview a saved entity offline** | Learning, rule development, or validating a customer sample without any network calls. | CSV item rows and one YAML rule. |
| **B. Middleware calls `/v1/commands`** | Another system already owns allocation and knows the exact device or Location Alias. | The normalized command request and adapter authentication. |
| **C. QuickBooks webhook creates direct commands** | A QuickBooks transaction truly releases pick, receiving, or alert work. | Intuit webhook setup, one enabled rule, and the item map. |
| **D. QuickBooks webhook creates a Voodoo Order** | Order, shipment, and item lifecycle provide more value than independent lights. | An `order` rule and Voodoo Order behavior. |
| **E. CDC finds update-compatible work** | Reconciliation or catch-up for rules that deliberately accept `Update`. | CDC entity list, time window, and Update-capable rules. |

### Path A: safe offline mapping

The CLI reads one saved QuickBooks JSON file, the YAML rules, and the CSV item
map. It prints normalized JSON and does not start the server, read OAuth tokens,
call QuickBooks, call Voodoo, or write an event record.

This is the fastest feedback loop while adapting a customer workflow.

### Path B: normalized commands from middleware

Post a command batch to `/v1/commands` when the caller already knows the final
target, text, quantity, color, and nonce. The adapter supplies request
validation, Voodoo credentials, dry-run output, idempotency, and event history.

```text
customer middleware
      -> POST /v1/commands
      -> adapter validation and duplicate protection
      -> Voodoo device or Location Alias
```

This path avoids pretending that QuickBooks is a warehouse allocation system.

### Path C: QuickBooks webhook to direct commands

The default `invoice_created_direct` rule demonstrates this path:

```text
Invoice Create webhook
      -> durable queue
      -> background worker fetches the current Invoice
      -> rule selects positive-quantity item lines
      -> CSV resolves each item to one target
      -> one Voodoo command per mapped line
```

Use it only when Invoice creation genuinely means “ready to pick” for the
customer. Some companies invoice after shipping, so an Estimate, Sales Receipt,
custom field, or customer middleware trigger may be more appropriate.

### Path D: QuickBooks transaction to a Voodoo Order

The disabled `invoice_to_voodoo_order` example builds one stable Voodoo Order
containing a shipment and items. It can replace an existing copy and optionally
launch it.

Use this when lifecycle and grouping matter. Direct commands remain simpler for
one-time lights. Do not enable the direct Invoice rule and the Order rule
together unless both outcomes are intentional.

### Path E: Change Data Capture

CDC is an explicit reconciliation request, not a second form of the original
webhook. When `process=true`, this implementation enqueues each non-deleted CDC
record as operation `Update` and a deleted record as `Delete`.

That distinction matters: the default Invoice rule accepts `Create` and
`Manual`, not `Update`. CDC therefore does **not** replay a missed Create-only
Invoice rule. It can feed rules that explicitly accept `Update` or help an
operator inspect what changed.

## Quick start: complete a safe local dry run

The full beginner walkthrough is in
[Getting Started](docs/GETTING_STARTED.md). The shorter version below still
keeps every external action disabled.

### 1. Check the prerequisites

You need Python 3.11 or newer, Python's `venv` and `pip` support, and `curl` for
the local HTTP exercise.

```bash
python3 --version
curl --version
```

Run the remaining commands from the repository root.

### 2. Create a virtual environment and install the project

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
python -m pip install -r requirements-dev.txt
```

The editable package install is important. Installing only
`requirements-dev.txt` installs libraries but does not register this project's
`voodoo-qbo` command. The `-e` install does, and it lets Python source edits take
effect without reinstalling the project.

In a later terminal, reactivate the environment with:

```bash
source .venv/bin/activate
```

### 3. Create a safe laptop configuration

```bash
cp .env.example .env
chmod 600 .env
```

Before starting the service, edit these values in `.env`:

```env
SERVER_HOST=127.0.0.1
TLS_CERT_FILE=
TLS_KEY_FILE=
DRY_RUN=true
QBO_WORKER_ENABLED=false
```

The checked-in example already uses the local-safe host, TLS, and dry-run values.
This walkthrough additionally disables the worker until a QBO sandbox is
intentional. With both TLS paths blank, the service uses HTTP. Later, set both
paths to real readable files for direct HTTPS, or keep them blank when a reviewed
reverse proxy terminates HTTPS. Configuring only one path is rejected early.

`SERVER_HOST=127.0.0.1` limits the learning server to this machine.
`QBO_WORKER_ENABLED=false` keeps the background queue idle until you are ready to
connect a real QuickBooks sandbox. `DRY_RUN=true` prevents Voodoo network calls.

Replace the two example API-key values with long random local values. You can
generate one value at a time with:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Generate the Fernet key used for encrypted QuickBooks token storage:

```bash
python scripts/generate_fernet_key.py
```

Paste that output after `QBO_TOKEN_ENCRYPTION_KEY=`. Keep the same key for as
long as you need to read tokens stored in the matching SQLite database.

### 4. Map the sample Invoice without starting the server

```bash
voodoo-qbo --env-file .env map \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

The useful parts of the output look like this:

```json
{
  "commands": [
    {
      "device_id": "DEMO-DEVICE-001",
      "line1": "VR-WIDGET-A  x2",
      "line2": "MAIN:A-01-01",
      "quantity": 2
    },
    {
      "location": "PICK-B-02-03",
      "line1": "VR-WIDGET-B  x1",
      "quantity": 1
    }
  ],
  "mode": "direct",
  "rule": "invoice_created_direct"
}
```

The real output contains more display and callback fields. Two Invoice item
lines became two commands. The subtotal line was ignored. The first item uses
an exact device ID; the second uses a Voodoo Location Alias.

No external request or database write occurred. You can change the CSV or YAML
and rerun this command as often as useful.

### 5. Start the adapter in dry-run mode

```bash
python server.py
```

Leave that terminal open. In a second terminal, reactivate `.venv` and check:

```bash
curl --fail-with-body http://127.0.0.1:8443/healthz
curl --fail-with-body http://127.0.0.1:8443/readyz
```

`/healthz` answers “is the process running?” `/readyz` reports sanitized setup
facts. It should include:

```json
{
  "voodoo_configured": true,
  "enabled_rules": 1,
  "item_map_rows": 3,
  "worker_enabled": false,
  "dry_run": true
}
```

The full response also includes QuickBooks configuration and connection counts.
Dry-run mode counts as Voodoo-ready even without a working Voodoo API key.

### 6. Preview outbound Voodoo calls through HTTP

Replace `YOUR_LOCAL_KEY` with the value in `INBOUND_API_KEY`:

```bash
curl --fail-with-body --silent --show-error \
  --header 'X-API-Key: YOUR_LOCAL_KEY' \
  --header 'Content-Type: application/json' \
  --data @examples/normalized/device_commands.json \
  http://127.0.0.1:8443/v1/commands
```

A successful response contains:

- `"duplicate": false` for the first request;
- `"command_count": 2`;
- a nested `"dry_run": true`; and
- the Voodoo method, URL, and JSON that would have been sent.

Run the exact same `curl` command again. The top-level response should now
contain `"duplicate": true`. That is idempotency in action: the saved success
is replayed instead of executing the logical batch again.

Inspect the saved event records:

```bash
curl --fail-with-body --silent --show-error \
  --header 'X-API-Key: YOUR_LOCAL_KEY' \
  'http://127.0.0.1:8443/v1/events/recent?limit=10'
```

Stop the service with `Ctrl+C`. No device lighting is the expected result while
`DRY_RUN=true`.

## How the editable mapping works

Two small files contain the normal customer differences:

```text
saved or fetched QuickBooks entity
      -> config/qbo_rules.yaml chooses the workflow and display template
      -> config/item_locations.csv resolves each Item to a bin and target
      -> normalized Voodoo command or Order
```

### `config/item_locations.csv`

Each enabled row identifies a QuickBooks Item and exactly one outbound Voodoo
target:

```csv
realm_id,item_id,sku,item_name,device_id,location,bin,warehouse,...
*,101,VR-WIDGET-A,Widget A,DEMO-DEVICE-001,,A-01-01,MAIN,...
*,102,VR-WIDGET-B,Widget B,,PICK-B-02-03,B-02-03,MAIN,...
```

Read the first row as: “In any connected company, QuickBooks Item `101` is
Widget A in bin `A-01-01`, and outbound work targets exact device
`DEMO-DEVICE-001`.”

Read the second as: “Item `102` targets the configured Voodoo Location Alias
`PICK-B-02-03`.”

The resolver prefers Item ID, then SKU, then item name. An exact realm-specific
row outranks a `*` wildcard row for the same identity. Each resolved direction
must have one target, not both `device_id` and `location`.

One practical detail keeps this accurate: default transaction lines provide
their QBO Item ID and name, but this sample does not make an extra Item API read
to hydrate SKU. Use `item_id` for normal Invoice, Sales Receipt, Estimate, and
Purchase Order rows. SKU matching works for Item/low-stock entities, and a small
optional `item_loader` extension can add transaction SKU hydration when a
customer needs it. [Item mapping](docs/ITEM_MAPPING.md) explains that seam.

### `config/qbo_rules.yaml`

The enabled Invoice rule roughly says:

```yaml
- name: invoice_created_direct
  enabled: true
  entity: Invoice
  operations: [Create, Manual]
  action: direct
  direction: outbound
  command:
    line1: "{sku}  x{qty}"
    line2: "{warehouse}:{bin}"
    line4: "INV {doc_number}"
```

Read it from top to bottom:

1. `name` is the identifier used by the CLI and manual mapping route.
2. `enabled` is the rule's on/off switch.
3. `entity` selects the QuickBooks record type.
4. `operations` lists the event operations allowed to trigger the rule.
5. `action: direct` produces independent device commands.
6. `direction: outbound` selects normal pick targets from the CSV; inbound
   receiving rules can select the `receive_*` columns.
7. `command` is the editable Voodoo template. Text in braces inserts a mapped
   value.

The running service loads both files at startup. Restart it after an edit. The
offline CLI loads them fresh every time, which makes it ideal for iteration.

## A safe recipe for adapting a customer workflow

1. Obtain a synthetic or carefully sanitized QuickBooks entity shaped like the
   customer's real API response.
2. Decide which business moment actually releases physical work.
3. Add the necessary Item IDs and exactly one Voodoo target per direction to
   `config/item_locations.csv`.
4. Copy the closest rule, give it a descriptive name, and keep only the entity,
   operations, conditions, and action the workflow needs.
5. Adjust display templates, color, sound, duration, and unmapped behavior.
6. Run `voodoo-qbo ... map` after every small edit.
7. Verify every command, skipped line, quantity, target, and nonce—not only the
   first line.
8. Add a synthetic example and focused automated test.
9. Exercise the HTTP service with `DRY_RUN=true`.
10. Connect an Intuit sandbox and one approved test Voodoo target before any
    production rollout.

Start with one entity containing one or two item lines. Once that works, a
larger transaction is the same mapping repeated over more lines.

## Changes that usually do not need Python

| Desired change | Where to make it |
|---|---|
| Map another QuickBooks Item | Add or edit a row in `config/item_locations.csv`. |
| Use a different bin or warehouse label | Change the row's `bin` or `warehouse`. |
| Use a Location Alias instead of a fixed device | Clear `device_id` and set `location`. |
| Use separate receiving targets | Set the row's `receive_device_id` or `receive_location` and `receive_bin`. |
| Show different device text | Change `line1` through `line5` in a YAML rule. |
| Change color, sound, or duration | Override `color`, `sound`, or `seconds` in the rule. |
| Choose another QuickBooks entity or operation | Copy a rule and change `entity` and `operations`. |
| Skip or reject unmapped lines | Set `on_unmapped: skip` or `on_unmapped: error`. |
| Create a Voodoo Order | Adapt the disabled `invoice_to_voodoo_order` rule. |
| Protect a route differently | Change the matching authentication settings in `.env`. |
| Change URLs, timeouts, storage paths, or dry-run state | Change `.env`. |
| Forward Voodoo callbacks | Set `FEEDBACK_URL` and the matching `FEEDBACK_*` settings. |

Python changes are generally reserved for a new transport, a new mapping action,
a different persistence design, or application behavior the existing rules
cannot express. The [code tour](docs/CODE_TOUR.md) shows the smallest component
to inspect when that is genuinely necessary.

## Included rule examples

Only `invoice_created_direct` is enabled by default.

| Rule | Default | Starting point for |
|---|---:|---|
| `invoice_created_direct` | enabled | Direct picks when a newly created Invoice releases work. |
| `sales_receipt_created_direct` | disabled | Sales Receipt fulfillment or counter stock. |
| `accepted_estimate_direct` | disabled | A customer-confirmed Estimate status used as a pre-pick signal. |
| `purchase_order_receiving_direct` | disabled | Receiving or putaway guidance using `receive_*` CSV targets. |
| `inventory_low_stock_alert` | disabled | A visual exception for Item quantity at or below its threshold. |
| `invoice_to_voodoo_order` | disabled | One Invoice mapped to one Voodoo Order. |
| `invoice_void_delete_voodoo_order` | disabled | Abort and delete the stable Voodoo Order after a matching void/delete event. |

These are editable examples, not accounting rules that fit every company. Enable
only the smallest set you have intentionally tested. Overlapping rules all run
when they match.

## Webhooks, jobs, and retries

An Intuit webhook is a short notification. The receiver:

1. reads the exact raw body;
2. verifies its HMAC signature when required;
3. parses one or more entity-change notices;
4. rejects or discards unapproved realms when configured;
5. inserts new notices into the SQLite job queue; and
6. returns HTTP 200 without calling QuickBooks or Voodoo.

The background worker later claims a pending job, fetches the complete current
entity from QuickBooks, finds matching enabled rules, maps them, and executes the
result. Ordinary processing failures are retried with increasing delays until
`QBO_WORKER_MAX_ATTEMPTS` is reached.

There is one important starter limitation: if the process stops after a job has
been marked `processing`, that job is **not automatically reclaimed** when the
service restarts. The current queue selector only claims `pending` and `retry`
jobs. Inspect `/v1/qbo/jobs/recent`, determine whether any external side effect
occurred, and deliberately repair or re-enqueue the work. Do not delete the
SQLite database merely to hide the state.

Generic idempotent API/event claims have separate stale-claim handling, but that
must not be confused with automatic recovery of a `qbo_jobs` row.

## OAuth connection details worth knowing

QuickBooks OAuth uses these stages:

```text
authenticated user asks this adapter to connect
      -> adapter creates a one-time state value
      -> browser authorizes a QuickBooks company at Intuit
      -> Intuit redirects to /oauth/qbo/callback
      -> adapter validates and consumes state
      -> authorization code becomes encrypted access/refresh tokens
```

The access and refresh tokens are encrypted before being stored in SQLite. The
one-time OAuth `state` value is stored **raw** in the `oauth_states` table. A
valid callback consumes and deletes it; expiration makes it invalid, and later
state creation cleans expired rows. It is not a QuickBooks access token, but it
protects the authorization flow, so the SQLite file still deserves
sensitive-state handling.

With the default `INBOUND_AUTH_TYPE=api_key`, simply typing
`/oauth/qbo/connect` into a browser does not work because the browser does not
add the required `X-API-Key` header. Fetch the redirect without following it:

```bash
curl --include --silent --show-error \
  --header 'X-API-Key: YOUR_INBOUND_KEY' \
  https://your-adapter.example.com/oauth/qbo/connect
```

Look for `HTTP 307` and a `location:` header containing an Intuit URL. Copy that
complete Intuit URL into the browser. Do not use a command that forwards your
adapter API key to another host. Intuit returns to the configured callback,
which is protected by the one-time state rather than inbound API-key auth.

The redirect URI in `.env`, the Intuit developer application, and the externally
reachable adapter URL must match exactly. Complete local mapping and dry-run
exercises before adding this live boundary.

## Closed-loop callbacks

Voodoo can send a device acknowledgement or an Order business event to:

```text
https://your-adapter.example.com/v1/callbacks/voodoo
```

Callback authentication is **header-only**. With the default callback API-key
mode, configure the callback sender to include:

```text
X-API-Key: <the VOODOO_CALLBACK_API_KEY value>
```

Do not append `?api_key=...` to the callback URL. Query parameters are treated as
callback payload fields by the GET route; the authentication middleware checks
headers before that route runs. Basic and bearer callback modes likewise use the
`Authorization` header.

The receiver stores the callback once, correlates it through `nonce` or
`voodoo_nonce`, and optionally forwards it to `FEEDBACK_URL`. It deliberately
does **not** create or modify a QuickBooks transaction automatically. Whether a
physical pick should change accounting, inventory, fulfillment, a WMS, or
nothing at all is a customer business decision.

See [Closed-loop callbacks](docs/CLOSED_LOOP.md) before enabling forwarding.

## Primary HTTP endpoints

FastAPI provides interactive documentation at `/docs` and live OpenAPI JSON at
`/openapi.json`.

| Method | Endpoint | Purpose | Authentication |
|---|---|---|---|
| `GET` | `/healthz` | Confirm that the process is responding. | Public |
| `GET` | `/readyz` | Show sanitized readiness information. | Public |
| `GET` | `/v1/config` | Describe rules, item map, environment, and dry-run state. | Ordinary inbound |
| `POST` | `/v1/commands` | Validate and execute normalized device commands. | Ordinary inbound |
| `POST` | `/v1/orders/sync` | Create or replace a Voodoo Order. | Ordinary inbound |
| `GET` | `/oauth/qbo/connect` | Begin QuickBooks authorization. | Ordinary inbound |
| `GET` | `/oauth/qbo/callback` | Complete the Intuit redirect and token exchange. | One-time OAuth state |
| `POST` | `/v1/qbo/webhooks` | Verify by default and enqueue Intuit notifications. | Default-on Intuit HMAC; unsigned only in explicit isolated-lab mode |
| `POST` | `/v1/qbo/map/{entity_type}` | Preview a supplied entity through one rule. | Ordinary inbound |
| `POST` | `/v1/qbo/cdc/{realm_id}` | Request CDC and optionally enqueue records. | Ordinary inbound |
| `GET`, `POST` | `/v1/callbacks/voodoo` | Receive Voodoo callbacks. | Callback credential header |
| `GET` | `/v1/qbo/jobs/recent` | Inspect recent queue jobs. | Ordinary inbound |
| `GET` | `/v1/events/recent` | Inspect recent idempotent event records. | Ordinary inbound |

See the [API guide](docs/API.md) for the complete route contract.

## Files created while the service runs

With the example local paths, the service creates:

| Path | Contents | Why it matters |
|---|---|---|
| `var/events.sqlite3` plus SQLite `-wal`/`-shm` files | Event payloads/results, webhook jobs, raw one-time OAuth states, and encrypted QBO tokens. | Protect and back it up according to customer policy. Keep the Fernet key with the backup process. |
| `var/voodoo-qbo.log` | Application messages and errors. | Payload logging is off by default, but logs can still contain identifiers and operational details. |

These paths are ignored by Git. The production installer uses dedicated system
paths. SQLite token records cannot be decrypted without the same
`QBO_TOKEN_ENCRYPTION_KEY`; the key alone is also insufficient without the
database.

## Repository tour

| Path | What a newcomer will find there |
|---|---|
| `config/item_locations.csv` | The easiest customer customization: QuickBooks Item to bin and Voodoo target rows. |
| `config/qbo_rules.yaml` | Editable entity/operation triggers and Voodoo templates. |
| `examples/qbo/` | Synthetic QuickBooks entities, webhooks, Item data, and CDC responses. |
| `examples/normalized/` | Requests that already use the adapter's stable Voodoo-facing shapes. |
| `examples/callbacks/` | Synthetic Voodoo callback bodies. |
| `voodoo_quickbooks_online/` | The Python package: routes, configuration, mapping, clients, OAuth, webhook parsing, queue, and state. |
| `scripts/` | Small tools for mapping, key generation, signatures, CDC, validation, OpenAPI, and link checks. |
| `quickbooks/` | Intuit-specific setup notes and JSON Schemas. |
| `deployment/` | Ubuntu installer and systemd service example. |
| `tests/` | Isolated behavior checks; external calls are faked. |
| `server.py` | A small entry point that loads `.env` and starts Uvicorn. |

For a guided source walkthrough, see [Code Tour](docs/CODE_TOUR.md).

## Helpful commands

Run these after activating `.venv`:

| Command | What it does |
|---|---|
| `voodoo-qbo --env-file .env map ...` | Translate one saved QuickBooks entity without network calls or state writes. |
| `voodoo-qbo --env-file .env serve` | Start the web adapter using the selected environment file. |
| `voodoo-qbo --env-file .env connections` | List locally stored QBO connection metadata without printing tokens. |
| `python server.py` | Start the adapter using the default `.env`. |
| `python scripts/generate_fernet_key.py` | Generate a Fernet key for QBO token encryption. |
| `python scripts/sign_webhook.py TOKEN FILE` | Compute the HMAC signature accepted by the sample webhook receiver. |
| `python scripts/validate_examples.py` | Validate schemas, examples, YAML, CSV, and JSON. |
| `python scripts/check_markdown_links.py` | Check local documentation links. |
| `pytest -q` | Run the isolated automated test suite. |
| `make check` | Run lint, formatting checks, compilation, examples, links, OpenAPI consistency, and tests. |

`make install` installs the development requirements, but it does not install
the local package or register `voodoo-qbo`. Use `python -m pip install -e .` as
shown in the quick start.

## Development and validation

The complete repository check is:

```bash
ruff check .
ruff format --check .
python -m compileall -q voodoo_quickbooks_online tests scripts server.py
python scripts/validate_examples.py
python scripts/check_markdown_links.py
python scripts/generate_openapi.py --check
pytest -q
```

The tests use fakes and temporary files; they do not require live Intuit
credentials or a physical Voodoo device. This makes them safe to run while
learning or changing mappings.

## Moving from preview to a real deployment

Treat live activation as a series of small proofs:

1. **Offline mapping:** synthetic or sanitized entity, local CSV/YAML, no network.
2. **Local adapter:** normalized HTTP request with `DRY_RUN=true`.
3. **Intuit sandbox connection:** real OAuth boundary, no production company.
4. **Sandbox webhook:** one supported entity and one enabled rule.
5. **Test Voodoo target:** one approved device or Location Alias.
6. **Non-production closed loop:** record callbacks before forwarding business actions.
7. **Production pilot:** one company and one workflow with monitoring.
8. **Broader rollout:** extend the proven CSV/rule pattern deliberately.

Before enabling a real device:

- confirm that the QuickBooks event means physical work is ready;
- verify every Item ID, target, quantity, display line, and nonce;
- replace all placeholder credentials;
- keep independent inbound, callback, Voodoo, Intuit, and feedback credentials;
- use trusted TLS and leave outbound TLS verification enabled;
- set `QBO_ALLOWED_REALMS` to the approved company IDs;
- protect the Fernet key, SQLite files, logs, and backups;
- add monitoring for failed and unexpectedly `processing` jobs; and
- begin with one controlled physical action.

For a persistent host, follow the [Ubuntu deployment guide](docs/DEPLOYMENT_UBUNTU.md).

## If something does not work yet

Most first-run problems are small configuration mismatches:

- **`voodoo-qbo: command not found`:** activate `.venv` and run
  `python -m pip install -e .`; requirements alone do not install the command.
- **The service reports a certificate-file error:** clear both configured
  `TLS_CERT_FILE` and `TLS_KEY_FILE` values for local HTTP, or supply two real
  readable files.
- **`401` on an ordinary `/v1/` route:** send the credential selected by
  `INBOUND_AUTH_TYPE`; the default is `X-API-Key`.
- **`401` on the Voodoo callback route:** send the callback credential in a
  header. A query-string API key is not supported.
- **The map command says the rule did not match:** confirm that it is enabled and
  accepts the supplied entity and operation. The CLI default operation is
  `Manual`.
- **A line appears under `skipped`:** no enabled CSV row matched the identities
  available to the mapper. Normal transaction wiring usually supplies Item ID
  and name; see the SKU caveat in the item-mapping guide.
- **`/readyz` returns `503`:** confirm at least one rule and one item-map row load,
  and either keep `DRY_RUN=true` or configure a Voodoo API key.
- **A CDC result did not run the default Invoice rule:** CDC records are enqueued
  as `Update`; the default rule is Create/Manual only.
- **A job remains `processing` after a restart:** the current durable queue does
  not automatically reclaim it. Investigate before deliberately repairing or
  re-enqueueing work.
- **Typing the OAuth connect URL in a browser returns `401`:** under API-key auth,
  fetch the 307 redirect with an authenticated `curl` request and copy its
  `location` URL into the browser.

The [troubleshooting guide](docs/TROUBLESHOOTING.md) provides more focused checks.

## Documentation map

You do not need to read every document first. Choose the one matching your next
question:

- [Getting started: first safe local run](docs/GETTING_STARTED.md)
- [Glossary for first-time integration developers](docs/GLOSSARY.md)
- [Code tour: how the Python pieces fit together](docs/CODE_TOUR.md)
- [Architecture](docs/ARCHITECTURE.md)
- [QuickBooks setup](docs/QBO_SETUP.md)
- [OAuth](docs/OAUTH.md)
- [Webhooks and CDC](docs/WEBHOOKS.md)
- [Item and device mapping](docs/ITEM_MAPPING.md)
- [Workflow recipes](docs/WORKFLOWS.md)
- [Adapter API](docs/API.md)
- [Closed-loop callbacks](docs/CLOSED_LOOP.md)
- [Ubuntu deployment](docs/DEPLOYMENT_UBUNTU.md)
- [Security and operations](docs/SECURITY_AND_OPERATIONS.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Validation](docs/VALIDATION.md)
- [Official references and source boundaries](docs/REFERENCES.md)
- [Repository security guidance](SECURITY.md)
- [Contributing](CONTRIBUTING.md)

## What this sample intentionally does not decide

- It does not decide which accounting event releases warehouse work for a
  customer.
- It does not turn QuickBooks into a WMS or provide bin allocation, wave
  planning, lot/serial selection, FIFO/FEFO, or replenishment logic.
- It does not assume the synthetic entities exactly match every company.
- It does not update QuickBooks automatically after a Voodoo callback.
- It does not make CDC replay Create-only behavior.
- It does not automatically recover a webhook job left in `processing` by a
  process crash.
- It does not coordinate SQLite state across several service instances.
- It does not include Docker packaging.

Those boundaries keep the starter honest and adaptable. The repository supplies
the connection, validation, mapping, and duplicate-protection mechanics; the
customer team supplies the authoritative business trigger, item/bin ownership,
target relationship, credentials, and accounting decision.

## Security summary

- Never commit `.env`, QuickBooks tokens, Voodoo keys, TLS private keys,
  databases, or logs.
- Keep trusted TLS verification enabled for Intuit, Voodoo, and feedback calls.
- Require Intuit webhook signatures.
- Use different credentials for ordinary inbound routes and Voodoo callbacks.
- Use a stable Fernet key stored outside the repository; back it up together
  with the SQLite state it protects.
- Remember that SQLite stores raw payloads and one-time OAuth state values even
  though QuickBooks access and refresh tokens are encrypted.
- Keep `LOG_PAYLOADS=false` unless recording business data has been explicitly
  approved.
- Use `QBO_ALLOWED_REALMS` in production.

See [SECURITY.md](SECURITY.md) and
[Security and Operations](docs/SECURITY_AND_OPERATIONS.md).

## Disclaimer

This is sample integration code, not an Intuit, QuickBooks, or Voodoo Robotics
product. Confirm entity availability, OAuth and webhook settings, accounting
meaning, tax and inventory behavior, warehouse allocation, device commands, and
callback actions with the customer team. Test in Intuit and Voodoo
non-production environments before production use.

## License and reuse

The project uses the MIT License. See [LICENSE](LICENSE). It is meant to be
adapted: keep the reusable mechanics, change the small configuration pieces that
express the customer's process, and add focused code only when the desired
behavior genuinely falls outside those boundaries.
