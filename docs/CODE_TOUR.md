# Code tour: how the QuickBooks adapter fits together

This guide is for a programmer who understands basic Python but may not have
built an API, OAuth client, webhook receiver, durable worker, or integration
service before.

You do not need to read every source file in order. The package is divided by
responsibility so you can follow one request journey and stop at the
customization boundary that matters to you.

By the end of this tour, you should be able to answer:

- Where does the service start?
- Which code reads `.env`?
- How does a saved Invoice become a Voodoo command?
- What happens between an Intuit webhook and the background worker?
- Where are OAuth state and encrypted tokens stored?
- How do retries and duplicate protection differ?
- Where should a normal customer change be made?
- Which tests provide the closest executable example?

If terms such as *route*, *entity*, *realm*, *idempotency*, or *nonce* are new,
keep the [glossary](GLOSSARY.md) open while reading.

## The one-minute code map

At a high level, the service is one coordinator surrounded by focused helpers:

```text
                         config.py
                           settings
                              |
                              v
Intuit / caller -------> app.py <--------- Voodoo callback
                         routes
                      coordination
                       /    |    \
                      v     v     v
             rules + mapper |   state.py
                    clients |   SQLite
                            worker.py
```

The important customization boundary is:

```text
customer QuickBooks JSON
      -> config/qbo_rules.yaml
      -> config/item_locations.csv
      -> stable Python models
      -> Voodoo API
```

Most changes to Items, bins, targets, trigger operations, display text, colors,
or workflow selection stop at the CSV or YAML. The Python package supplies the
reusable transport, validation, OAuth, state, and execution mechanics.

## A comfortable way to read the repository

Use this order instead of opening the largest file first:

1. Run the offline example in [Getting Started](GETTING_STARTED.md).
2. Compare `examples/qbo/invoice.json` with `config/item_locations.csv`.
3. Find `invoice_created_direct` in `config/qbo_rules.yaml`.
4. Read the small `_map()` function in `voodoo_quickbooks_online/cli.py`.
5. Follow `TransactionMapper.map_rule()` in `transactions.py`.
6. Read the matching mapping tests in `tests/test_transactions.py`.
7. Only then follow the HTTP or webhook path in `app.py`.

This gives each abstraction a concrete input and output. You can understand one
customer mapping without first understanding OAuth or background threads.

## Repository-level files and directories

| Path | Responsibility | Start here when... |
|---|---|---|
| `README.md` | Project scope, safe quick start, supported paths, and operational boundaries. | You need the overall picture. |
| `.env.example` | Template for every runtime setting. | A URL, credential, timeout, path, or feature switch changes. |
| `config/qbo_rules.yaml` | Entity/operation rules and Voodoo output templates. | The trigger or displayed action changes. |
| `config/item_locations.csv` | Item, realm, bin, barcode, and Voodoo target relationship. | A product or physical target changes. |
| `examples/` | Synthetic QuickBooks, normalized, and callback payloads. | You need safe reproducible input. |
| `voodoo_quickbooks_online/` | The importable Python package. | Application behavior must change. |
| `tests/` | Isolated examples of inputs, dependencies, and expected results. | You want the fastest proof of existing behavior. |
| `scripts/` | Small operational and development utilities. | You need mapping, keys, signatures, CDC, schemas, or checks. |
| `quickbooks/` | Intuit-specific notes and JSON Schemas. | You are configuring the Intuit side or validating contracts. |
| `deployment/` | Ubuntu installer and systemd unit. | You are moving from a checkout to a persistent service. |
| `server.py` | Small default `.env` launcher. | You want to start the local service. |
| `pyproject.toml` | Package metadata, dependencies, console command, and tool settings. | Installation or packaging changes. |

## Package modules by responsibility

| Module | Plain-language responsibility |
|---|---|
| `app.py` | Creates FastAPI, applies route authentication, coordinates mapping/execution, exposes endpoints, and wires the worker. |
| `config.py` | Loads `.env`/environment variables, converts types, normalizes values, and rejects incomplete authentication choices. |
| `auth.py` | Checks API-key, Basic, bearer, or intentionally disabled header authentication. |
| `qbo_oauth.py` | Creates Intuit authorization URLs, validates one-time state, exchanges/refreshes tokens, and encrypts token values. |
| `qbo_client.py` | Calls the QuickBooks Accounting API to read entities, query, or request CDC. |
| `qbo_webhooks.py` | Verifies Intuit HMAC signatures and parses CloudEvents or legacy notifications. |
| `rules.py` | Loads YAML rules and selects enabled rules by entity, operation, status, and custom fields. |
| `item_map.py` | Loads the CSV and resolves a QBO Item to exactly one outbound or receiving target. |
| `transactions.py` | Extracts transaction lines, formats templates, and builds direct, low-stock, Order, or Order-action results. |
| `models.py` | Uses Pydantic to validate normalized commands, Orders, and selected API request bodies. |
| `clients.py` | Calls Voodoo or optionally forwards a Voodoo callback to customer middleware; implements Voodoo dry run. |
| `state.py` | Owns SQLite tables for event history, OAuth state, encrypted token records, and webhook jobs. |
| `worker.py` | Claims queued QBO jobs, fetches current entities, applies rules, retries normal failures, and saves results. |
| `cli.py` | Implements `voodoo-qbo serve`, `map`, and `connections`. |
| `logging_setup.py` | Configures readable console and optional file logging. |
| `errors.py` | Defines exceptions translated into focused HTTP responses by `app.py`. |
| `__init__.py` | Exposes the package version. |

The rest of this guide follows real journeys through those modules.

## Journey 1: offline Invoice mapping

Start with the command from Getting Started:

```bash
voodoo-qbo --env-file .env map \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

The call path is deliberately short:

```text
installed `voodoo-qbo` entry point
      -> cli.main()
      -> argparse selects the `map` subcommand
      -> cli._map()
      -> Settings.from_env()
      -> RuleSet(qbo_rules.yaml)
      -> ItemLocationMap(item_locations.csv)
      -> TransactionMapper.map_rule()
      -> json.dumps() to standard output
```

### The console entry point

`pyproject.toml` registers:

```toml
[project.scripts]
voodoo-qbo = "voodoo_quickbooks_online.cli:main"
```

That entry is created when the package is installed, for example with:

```bash
python -m pip install -e .
```

Installing `requirements-dev.txt` alone installs dependencies but does not
register the local console command.

### `cli._map()`

The function in `cli.py` performs six understandable operations:

1. load settings;
2. load rules;
3. load item rows;
4. parse the input JSON object;
5. select one named rule; and
6. map and print the normalized result.

It never creates `EventStore`, `QBOClient`, or `VoodooClient`. That absence is
why the command has no OAuth, QuickBooks, Voodoo, queue, or event-history side
effects.

### `RuleSet.matching()`

The rule loader normalizes entity names and operation capitalization, then
filters candidates by:

- `enabled`;
- exact canonical entity type;
- allowed operation or `Any`; and
- optional status/custom-field conditions.

The CLI default operation is `Manual`. The default Invoice rule lists both
`Create` and `Manual`, so it works for the tutorial and for created webhooks.

### `TransactionMapper.map_rule()`

This method dispatches by rule action:

```text
direct        -> _map_direct()
order         -> _map_order()
order_actions -> _map_order_actions()
low_stock     -> _map_low_stock()
```

For the Invoice example, `_map_direct()`:

1. builds shared values such as realm, entity ID, document number, customer,
   operation, and SyncToken;
2. extracts positive-quantity item lines;
3. asks `ItemLocationMap` to resolve each line;
4. formats the YAML command template;
5. includes an integer quantity when possible;
6. builds a stable nonce; and
7. returns commands plus any skipped lines.

This is the key boundary: once the mapper returns a normalized command, later
code does not need to know where QuickBooks stored the Item reference.

### Best tests to read

Open `tests/test_transactions.py` and find:

- `test_extract_sales_lines_skips_subtotal`;
- `test_direct_mapping`;
- `test_direct_mapping_skips_unmapped`;
- `test_order_mapping`; and
- `test_low_stock_mapping`.

Each test shows a small input, one call, and explicit expected values. Tests are
often easier to learn from than starting with every branch in the implementation.

## Journey 2: starting the web service

Two supported launchers reach the same application:

```bash
python server.py
```

or:

```bash
voodoo-qbo --env-file .env serve
```

The startup journey is:

```text
launcher
      -> Settings.from_env()
      -> app.create_app(settings)
      -> construct state, clients, OAuth, rules, CSV, mapper, processor
      -> Uvicorn listens on configured host/port/TLS files
      -> FastAPI lifespan starts worker if enabled
```

### `Settings.from_env()`

`config.py` centralizes runtime choices. It:

- reads `.env` without overriding already-exported shell variables;
- converts friendly booleans and numbers;
- expands configured paths;
- adds a trailing slash to the Voodoo base URL;
- requires both TLS paths together or neither;
- limits the server port range;
- validates authentication modes and required credential fields; and
- exposes readiness helpers such as `voodoo_ready`.

The checked-in `.env.example` leaves both TLS paths blank for a safe local HTTP
startup. A production deployment can set both to real readable files or let a
reviewed reverse proxy terminate HTTPS.

### `create_app()` dependency wiring

`app.create_app()` constructs defaults for all components but accepts optional
replacement objects. That is why tests can provide fake Voodoo, OAuth, QBO, and
feedback clients without network calls.

The created objects are also attached to `app.state`, which makes their runtime
configuration available to routes and tests.

### The background worker lifespan

FastAPI's lifespan context starts the worker thread only when
`QBO_WORKER_ENABLED=true`. Shutdown asks the thread to stop and joins it for a
bounded time.

For the first local run, disabling the worker makes the service quieter. Direct
API mapping and dry-run commands still work.

## Journey 3: an ordinary API request

Consider `POST /v1/commands`:

```text
HTTP request
      -> request_security middleware
      -> Pydantic CommandBatchRequest validation
      -> process_with_idempotency()
      -> execute_commands()
      -> VoodooClient.send_command()
      -> save result in EventStore
      -> JSON response
```

### Request middleware

The middleware in `app.py` runs before a route. It:

1. rejects a declared body larger than `MAX_REQUEST_BYTES`;
2. classifies the URL into a trust boundary; and
3. calls `authenticate_headers()` with the matching credentials.

The main path groups are:

| Path | Authentication owner |
|---|---|
| `/v1/callbacks/voodoo...` | Separate callback settings. |
| `/v1/qbo/webhooks` | Intuit HMAC verification inside the route. |
| `/oauth/qbo/callback` | One-time OAuth state. |
| other `/v1/...` and `/oauth/qbo/...` | Ordinary inbound settings. |
| root, health, readiness, docs | Public by default. |

Header authentication is centralized here, so adding a route beneath an
existing protected prefix automatically places it in that broad trust boundary.

### Pydantic models

`models.DeviceCommand` requires exactly one target:

- `device_id` for a precise device; or
- `location` for a Voodoo Location Alias.

It also gives common command fields predictable types. Invalid input becomes a
FastAPI validation response before the Voodoo client runs.

### Parent and child idempotency

`process_with_idempotency()` creates a parent event key from the explicit HTTP
header, request `event_id`, or deterministic payload hash. It claims that key in
the `events` table before executing work.

`execute_commands()` creates a child key for every command using the parent key,
command position, and a payload hash. Suppose command 1 succeeds and command 2
fails:

```text
first attempt:  command 1 succeeds -> command 2 fails
same retry:     command 1 replays   -> command 2 can run again
```

This prevents a later batch failure from blindly relighting an already completed
earlier command.

### Voodoo dry run

`clients.VoodooClient._request()` returns this kind of structure when
`DRY_RUN=true`:

```json
{
  "dry_run": true,
  "method": "POST",
  "url": "https://www.voodoodevices.com/api/device/DEMO-DEVICE-001/",
  "json": {}
}
```

The dry-run branch returns before obtaining headers or making a network request.
The route still writes local event state, which is useful for testing duplicate
behavior.

## Journey 4: an Intuit webhook

The webhook journey crosses more components:

```text
Intuit POST /v1/qbo/webhooks
      -> read exact raw bytes
      -> verify HMAC in qbo_webhooks.py (safe default)
      -> parse change events
      -> filter allowed realms
      -> enqueue unique qbo_jobs rows in state.py
      -> return HTTP 200

background worker later
      -> claim pending/retry job
      -> determine whether any enabled rule could use it
      -> fetch current entity through qbo_client.py
      -> match conditions in rules.py
      -> map in transactions.py
      -> execute via app.py / clients.py
      -> save job result or schedule retry
```

### Why signature verification uses raw bytes

`qbo_webhooks.verify_intuit_signature()` calculates HMAC-SHA256 over the exact
request body and compares the Base64 result with the `intuit-signature` header.

The route performs this step when `QBO_WEBHOOK_REQUIRE_SIGNATURE=true`, which is
the safe default and required production posture. Setting it false intentionally
skips HMAC and belongs only in a tightly isolated local intake/parser exercise.

Parsing and re-serializing JSON first could change spaces or key ordering and
therefore change the signature. The route verifies the original bytes before
calling the parser.

### CloudEvents and legacy input

`parse_intuit_webhook()` accepts:

- a current CloudEvents-style array; or
- a legacy object containing `eventNotifications`.

It converts either representation into `QBOChangeEvent` objects with event key,
realm, entity type, entity ID, operation, event time, and raw notice.

Unknown entity names can be retained in a cleaned form by the webhook parser,
but the worker ignores them when `qbo_client.canonical_entity_type()` does not
support them.

### The short acknowledgement path

The webhook route does not call QuickBooks or Voodoo. It verifies, parses,
filters, and durably enqueues. This keeps the response path small and lets slow
or temporarily failing work happen later.

Repeated event keys are counted as duplicates because `qbo_jobs.event_key` is
unique.

### Worker rule preselection

Before fetching the entity, `QBOJobProcessor._potential_rules()` asks whether an
enabled rule accepts that entity and operation. If no rule could use the job, the
worker saves an ignored success without making a QuickBooks API call.

For Delete/Void jobs where every potential rule is `order_actions`, the worker
can build a minimal entity from the saved entity ID instead of fetching a record
that may no longer be readable.

### Normal retries versus a process crash

If `process_job()` raises, `process_one()` records `retry` with an increasing
delay until `QBO_WORKER_MAX_ATTEMPTS`, then records `failed`.

There is an important difference when the whole process stops after
`claim_next_qbo_job()` changes a row to `processing`: the job selector only
claims `pending` and due `retry` rows. This starter does **not** automatically
return that `processing` row to the queue after restart.

Operators must inspect the job and any event/Voodoo evidence, decide whether an
external side effect occurred, and deliberately repair or re-enqueue it. A
timeout setting used by the generic event ledger must not be described as QBO
job auto-recovery.

### Best tests to read

- `tests/test_webhooks.py` covers parsing and signatures.
- `tests/test_app.py::test_webhook_signature_and_queue` covers the HTTP boundary.
- `tests/test_worker.py` covers ignored jobs, successful work, and retries.
- `tests/test_state.py` covers queue claims and state transitions.

## Journey 5: item resolution and templates

Mapping has two customer-owned inputs with separate jobs.

### `RuleSet` decides “should this workflow run?”

The YAML rule owns:

- entity;
- operation;
- enabled state;
- optional status/custom-field filters;
- action type;
- pick or receiving direction;
- unmapped behavior; and
- command/Order templates.

### `ItemLocationMap` decides “where should this Item go?”

The CSV resolver scores candidates by identity and realm. In practical priority
order:

1. exact realm plus Item ID;
2. wildcard realm plus Item ID;
3. exact realm plus SKU;
4. wildcard realm plus SKU;
5. exact realm plus item name; and
6. wildcard realm plus item name.

The internal score makes Item ID stronger than SKU and SKU stronger than name;
an exact realm strengthens a row over `*` within the same identity type. Ties
fall back to earlier CSV row order, but duplicate business identities should be
treated as a configuration defect rather than relying on that tie-break.

That scoring describes the resolver's capability, not a promise that every path
has every identifier. Default transaction mapping supplies `ItemRef` ID/name and
does not inject the optional QBO Item loader, while the low-stock Item path has
the Item's SKU directly. See the item-mapping guide before relying on a SKU-only
transaction row.

After a row wins, the resolver selects outbound columns or receiving overrides.
It raises a focused mapping error if both device and alias are set, or if neither
usable target exists.

### `TransactionMapper` decides “what should Voodoo receive?”

The mapper combines entity values and resolved location values into a friendly
template dictionary. `_SafeFormat` renders a missing placeholder as an empty
string. A field is omitted only when the complete formatted result is empty;
literal text surrounding a missing placeholder remains.

Direct commands can display fractional quantities as text. The numeric
`quantity` field is included only when the value is a whole number. Voodoo Order
items require integer `ordered_quantity` and raise a mapping error for a
fractional line.

When `on_unmapped: skip`, direct mapping reports skipped lines. If every line is
unmapped, it returns mode `ignored`. The shared YAML default is `skip`, so an
Order rule should explicitly set `on_unmapped: error` to prevent a silently
incomplete Order. The supplied `invoice_to_voodoo_order` rule already makes that
safer choice.

## Journey 6: connecting a QuickBooks company with OAuth

The OAuth journey is:

```text
GET /oauth/qbo/connect with inbound auth header
      -> QBOOAuthManager.authorization_url()
      -> generate random state
      -> state.py stores raw state + expiration
      -> HTTP 307 Location: Intuit authorization URL
      -> user authorizes company in browser
      -> Intuit calls /oauth/qbo/callback?code=...&state=...&realmId=...
      -> validate and consume state
      -> exchange code at Intuit token endpoint
      -> encrypt access and refresh tokens with Fernet
      -> save token record by realm ID
```

### Why the connect route needs special handling in a browser

`/oauth/qbo/connect` is under the ordinary inbound trust boundary. With default
API-key auth, an address-bar request does not include `X-API-Key` and returns
`401`.

Use an authenticated `curl` request without following the redirect, then copy
the returned Intuit `location:` URL into the browser. This keeps adapter
authentication at the adapter boundary.

The callback route is intentionally exempt from inbound API-key auth because
Intuit cannot provide that private adapter header. The random, one-time OAuth
state protects callback integrity.

### What is and is not encrypted

`TokenCipher` uses the configured Fernet key to encrypt access and refresh token
strings before `EventStore.upsert_qbo_token()` writes them.

The OAuth state value is stored raw in the `oauth_states` SQLite table. A valid
callback consumes and deletes it; expiration makes it invalid, and later state
creation cleans expired rows. It is not an access token, but it is sensitive
flow state. Protect the database and its backups.

### Token refresh

`QBOOAuthManager.get_access_token()` returns a fresh stored access token when
possible. Near expiration it refreshes under a per-realm thread lock and stores
the newest access and refresh token pair.

`QBOClient` also handles an API `401` by forcing one refresh and retrying the
request once. GET-like QuickBooks calls use a requests session configured for
bounded network/status retries.

### Best tests to read

`tests/test_oauth_qbo_client.py` covers:

- authorization URL and one-time state;
- encryption round trips;
- code exchange and storage;
- refresh-token rotation;
- environment mismatch;
- QuickBooks entity retrieval; and
- one forced refresh after a `401`.

## Journey 7: Change Data Capture

`POST /v1/qbo/cdc/{realm_id}` calls `QBOClient.cdc()` with a list of supported
entities and a `changed_since` timestamp. `_extract_cdc_records()` flattens
supported entity lists out of the QuickBooks response.

If `process=false`, the route returns the CDC response and record count without
adding jobs.

If `process=true`, it enqueues:

- status `deleted` records as operation `Delete`; and
- every other record as operation `Update`.

That means CDC is not a historical reconstruction of the original event. A
record originally created during an outage is still enqueued as `Update` when
later found by CDC. The default `invoice_created_direct` rule accepts `Create`
and `Manual`, so it does not match that CDC job.

To use CDC for processing, intentionally enable an Update-capable rule and test
the business consequences. Otherwise use the response as reconciliation
evidence.

## Journey 8: a Voodoo callback

The callback journey is:

```text
Voodoo GET or POST /v1/callbacks/voodoo
      -> request middleware checks callback headers
      -> route turns query params or JSON into payload
      -> process_callback() classifies event
      -> build nonce + payload-hash event key
      -> claim/replay in EventStore
      -> optionally FeedbackClient.forward()
      -> save and acknowledge result
```

### Header-only callback authentication

The middleware authenticates before the route reads query parameters. In default
API-key mode, send `X-API-Key: <VOODOO_CALLBACK_API_KEY>`.

`?api_key=...` is not supported. On the GET route, it merely becomes a payload
field and authentication has already failed if the header is absent.

### Event classification and correlation

`process_callback()` classifies payloads containing:

- `order_event` as business/Order events;
- `acknack` as device events; or
- neither as unknown.

It chooses `voodoo_nonce`, then `nonce`, then a fallback label, and includes a
payload hash in the event key. An exact duplicate replays the saved result and is
not forwarded again after success.

### Optional feedback

`FeedbackClient.forward()` returns `{"enabled": false}` when `FEEDBACK_URL` is
blank. When configured, it sends either the full normalized envelope or the raw
callback body with its own authentication and idempotency header.

This module does not modify QuickBooks. A customer feedback endpoint can own a
carefully defined WMS, accounting, ticket, CRM, or other action without making
the Voodoo-facing route customer-specific.

## The four SQLite concerns

`state.EventStore` creates four tables in the same database:

| Table | Purpose | Sensitive contents |
|---|---|---|
| `events` | Generic idempotency claims, payloads, results, errors, and timestamps. | Raw business payloads and results. |
| `oauth_states` | One-time state values and expiration times. | Raw OAuth state values. |
| `qbo_tokens` | One token record per realm. | Encrypted access/refresh tokens plus expiration metadata. |
| `qbo_jobs` | Durable webhook/CDC work queue. | Entity identities, operations, raw notices, errors, and results. |

The generic `events` table and `qbo_jobs` queue have different claim logic:

- an old generic event claim can become retryable after
  `IDEMPOTENCY_PROCESSING_TIMEOUT_SECONDS`;
- a QBO job already marked `processing` is not selected again automatically.

Do not describe one mechanism as if it applies to the other.

SQLite runs in WAL mode. The live database may have `-wal` and `-shm` companion
files, which matters when designing backups.

## Error handling and logs

Focused exception types in `errors.py` separate mapping, OAuth, webhook, and
remote-service failures. `app.py` translates them into HTTP responses:

| Exception area | Typical HTTP result |
|---|---|
| Mapping | `422` with a focused mapping message. |
| OAuth input/state | `400`. |
| Malformed webhook | `400`; invalid signature is handled as `401`. |
| Idempotency conflict | `409`. |
| Remote QuickBooks, Voodoo, token, or feedback call | `502`. |

`logging_setup.py` configures console logging and optionally a file. It creates
the log directory when needed. `LOG_PAYLOADS=false` suppresses deliberate full
mapped/callback payload log messages, but errors and identifiers may still be
sensitive.

## Where should I make this change?

| Goal | First place to look | Python likely? |
|---|---|---:|
| Map another QBO Item | `config/item_locations.csv` | No |
| Change bin, warehouse, barcode, or device | `config/item_locations.csv` | No |
| Change displayed text, color, sound, or duration | `config/qbo_rules.yaml` | No |
| Use a different entity or operation | Copy/adapt a YAML rule | No |
| Require a transaction status or custom field | YAML rule condition | No |
| Choose direct commands versus a Voodoo Order | YAML `action` and related fields | No |
| Change credentials, URL, timeout, path, or worker switch | `.env` | No |
| Add another supported rule condition type | `rules.py`, tests, docs | Yes |
| Add another mapping action | `rules.py`, `transactions.py`, `app.py`, models/tests | Yes |
| Change item resolution to use a database/WMS | Replace or extend `item_map.py` behind the same responsibility | Yes |
| Support another QBO entity type | `qbo_client.py` canonical types, mapping behavior, tests, rules/docs | Usually |
| Change queue persistence or crash recovery | `state.py`, `worker.py`, operational tests/docs | Yes |
| Define a customer-specific callback business action | Prefer the configured customer feedback service | Usually outside this package |

Start at the narrowest row that fits. A configuration change is easier to
preview, review, and reuse than a customer-specific branch scattered through the
service.

## A safe workflow for a Python behavior change

1. Find the closest existing test.
2. Add or update a small test that states the desired result.
3. Use synthetic inputs and fake clients; do not require live credentials.
4. Make the smallest implementation change in the owning module.
5. Run the focused test while iterating.
6. Run the complete test and repository checks.
7. Update the relevant user guide, API description, or configuration example.
8. Regenerate `docs/openapi.json` if routes or request models changed.

Examples of focused commands:

```bash
pytest tests/test_transactions.py -q
pytest tests/test_item_map_rules.py -q
pytest tests/test_webhooks.py -q
pytest tests/test_worker.py -q
pytest tests/test_oauth_qbo_client.py -q
pytest tests/test_app.py -q
```

Complete handoff checks are listed in [Validation](VALIDATION.md) and the root
README.

## Small source-reading exercises

These exercises build confidence without changing production behavior.

### Exercise 1: follow one display value

Trace Invoice `DocNumber` `1047` through:

1. `examples/qbo/invoice.json`;
2. `TransactionMapper._base_values()` as `doc_number`;
3. YAML template `line4: "INV {doc_number}"`; and
4. the mapped `"line4": "INV 1047"` result.

### Exercise 2: follow one target

Trace Item ID `101` through:

1. the Invoice line's `ItemRef.value`;
2. `extract_transaction_lines()`;
3. `ItemLocationMap.resolve()`;
4. CSV row `device_id=DEMO-DEVICE-001`; and
5. `VoodooClient.send_command()` choosing `device/{id}/`.

### Exercise 3: follow one duplicate

Trace normalized `event_id=manual-demo-1047` through:

1. `CommandBatchRequest`;
2. `process_with_idempotency()`;
3. `make_event_key()`;
4. `EventStore.claim()`;
5. saved success; and
6. a second request returning `duplicate: true`.

### Exercise 4: compare queue and event claims

Read `EventStore.claim()` and `claim_next_qbo_job()` side by side. Notice that
the generic event claim checks age for stale `processing`, while the QBO job
query only selects `pending` and `retry`. This is the implementation basis for
the documented crash-recovery limitation.

## Related guides

- [Getting Started](GETTING_STARTED.md) runs the paths described here.
- [Glossary](GLOSSARY.md) explains unfamiliar terms.
- [Architecture](ARCHITECTURE.md) describes system-level boundaries.
- [Item Mapping](ITEM_MAPPING.md) focuses on the CSV contract.
- [Workflow Recipes](WORKFLOWS.md) focuses on YAML rules.
- [API](API.md) describes HTTP contracts.
- [Webhooks and CDC](WEBHOOKS.md) covers the Intuit notification path.
- [OAuth](OAUTH.md) covers company authorization and token lifecycle.
- [Closed Loop](CLOSED_LOOP.md) covers Voodoo callbacks and feedback.
- [Contributing](../CONTRIBUTING.md) describes the development workflow.

The code is intentionally small enough to follow one boundary at a time. Begin
with a concrete synthetic entity, keep the first change narrow, and let the tests
show you which reusable guarantees already exist around it.
