# Glossary for first-time integration developers

This glossary explains the terms used by this repository in plain language. It
is not meant to be memorized. Use it whenever a word in the README, a log
message, a setting, or the source code is unfamiliar.

Definitions are project-specific. For example, “job” below means one row in this
adapter's QuickBooks webhook queue, not every possible use of that word in
software.

## The systems and the data

### Adapter

The Python service in this repository. An adapter sits between systems that use
different data shapes or responsibilities. This adapter can receive QuickBooks
change notifications, fetch complete QuickBooks entities, turn them into Voodoo
actions, receive Voodoo callbacks, and retain operational history.

An adapter is sometimes called an integration service or middleware component.

### QuickBooks Online (QBO)

Intuit's hosted accounting and inventory application. This project targets
QuickBooks Online Plus or Advanced and uses the QuickBooks Online Accounting API.

QuickBooks tracks Items, transactions, quantities, and accounting information.
It is not a general bin-level warehouse management system, so this starter keeps
the item-to-bin/device relationship in a customer-owned CSV file.

### Plus and Advanced

QuickBooks Online subscription levels named in this starter's scope. A customer's
enabled features, permissions, custom fields, and workflow still need to be
confirmed in that customer's sandbox and subscription.

### Voodoo Robotics

The device and workflow system receiving the commands or Voodoo Orders built by
this adapter. A command can target a precise device or a configured Voodoo
Location Alias.

### WMS

Warehouse Management System. A WMS normally handles warehouse-specific concepts
such as locations, allocation, waves, replenishment, lots, serials, and picking
state.

QuickBooks is not used as a full WMS in this project. If a workflow needs true
allocation or multiple-bin decisions, a WMS or another customer service should
choose the target and can call `/v1/commands`.

### Customer middleware

Software owned or operated by the customer between systems. Middleware may
route, enrich, allocate, reshape, or audit messages. It can call this adapter's
normalized API when it already knows the correct Voodoo action.

### Entity

A QuickBooks record type. Supported types in this starter include `Invoice`,
`SalesReceipt`, `Estimate`, `PurchaseOrder`, `Purchase`, `Bill`, and `Item`.

An entity JSON object has fields such as `Id`, `SyncToken`, `Line`, or
`MetaData`, depending on its type.

### Transaction

A business record such as an Invoice, Sales Receipt, Estimate, or Purchase
Order. In this repository, `transactions.py` extracts relevant item lines and
turns them into normalized Voodoo work.

### Item

A QuickBooks product or service record. Transaction lines usually refer to an
Item through `ItemRef`. This starter prefers the stable QBO Item ID when matching
the customer CSV. The resolver can rank SKU and item name too, but normal
transaction wiring supplies ID/name rather than making an extra Item read for
SKU; Item/low-stock entities do supply SKU.

### Transaction line

One row inside a transaction's `Line` list. Only item-based, positive-quantity
lines become pick/receiving work. Subtotals and other non-item lines are not
device commands.

### Payload

The data carried by a request, webhook, queue job, callback, or saved example.
Most payloads here are JSON objects or arrays.

“Raw payload” means the bytes or data before the adapter reshapes them. “Mapped
payload” means the normalized result produced by the rule and item map.

### JSON

JavaScript Object Notation, the text data format used for API requests and
responses. JSON contains objects with named keys, arrays, strings, numbers,
booleans, and `null`.

Example:

```json
{
  "Id": "239",
  "DocNumber": "1047",
  "SyncToken": "2"
}
```

JSON uses double quotes. It does not support comments.

### YAML

A human-readable configuration format. `config/qbo_rules.yaml` uses YAML for
workflow rules and display templates.

Indentation is structural. Use spaces, keep copied blocks aligned, and rerun a
mapping or validation check after every edit.

### CSV

Comma-Separated Values, a table stored as text. The first row names columns and
each following row contains values.

`config/item_locations.csv` is the customer-owned table connecting QuickBooks
Items to warehouse labels and Voodoo targets. A comma inside a value must be
quoted according to CSV rules.

### Schema

A machine-readable description of an allowed data shape. The JSON Schemas under
`quickbooks/schemas/` describe sample webhook, command, Order, callback, and item
map contracts.

A schema can catch missing fields or wrong types. It cannot decide whether an
Invoice is the correct warehouse trigger for a customer.

### Synthetic sample

Invented example data that resembles a useful contract without containing a
real customer's records. The files under `examples/` are synthetic.

Synthetic data is safest for documentation, tests, demonstrations, and bug
reports.

### Sanitized payload

A real-shaped payload from which identifying or sensitive values have been
thoroughly removed or replaced. Sanitization must include nested addresses,
names, emails, references, descriptions, custom fields, and metadata—not only
the obvious top-level name.

Do not commit a production payload merely because a few identifiers were
redacted.

### Normalized data

A stable, customer-neutral shape used after source-specific details have been
translated. `/v1/commands` accepts normalized device commands, so a caller does
not need to send a QuickBooks entity when it already knows the final action.

## HTTP and APIs

### API

Application Programming Interface. An API is a documented way for programs to
request data or actions from one another.

This service exposes an HTTP API. It also calls the QuickBooks and Voodoo APIs.

### HTTP request

A message sent to a web server. The useful parts are:

| Part | Example | Purpose |
|---|---|---|
| Method | `POST` | The kind of operation. |
| URL | `/v1/commands` | The endpoint receiving it. |
| Headers | `X-API-Key`, `Content-Type` | Credentials and metadata. |
| Body | `{"commands": [...]}` | The submitted JSON data. |

### HTTP response

The server's answer. A response has a numeric status code, headers, and usually
a JSON body.

### Endpoint or route

One method-and-path combination handled by the service. For example,
`POST /v1/commands` and `GET /healthz` are different endpoints.

“Route” is common FastAPI terminology. Documentation often uses “endpoint” for
the same practical idea.

### HTTP method

The operation word at the start of a request:

- `GET` normally reads information;
- `POST` submits data or requests an action;
- `DELETE` removes a resource or local connection.

The method is part of the contract. Sending `GET` to a POST-only route will not
run the POST behavior.

### HTTP status code

A three-digit summary of the result:

| Range | Plain-language meaning |
|---|---|
| `2xx` | The server accepted or completed the request. |
| `4xx` | The caller needs to correct authentication, syntax, identity, or content. |
| `5xx` | The adapter or an external dependency could not complete the work. |

Common codes in this project include `200` success, `307` OAuth redirect, `401`
unauthorized, `409` idempotency conflict/already processing, `413` request too
large, `422` invalid mapped/request data, `502` remote API failure, and `503`
not ready.

### Header

A small named value sent alongside an HTTP request or response. Examples include
`X-API-Key`, `Authorization`, `Content-Type`, `intuit-signature`, and
`X-Idempotency-Key`.

Headers are separate from URL query parameters. This matters for Voodoo
callbacks: callback authentication is checked in headers; `?api_key=...` is not
an authentication mechanism in this service.

### Query parameter

A value after `?` in a URL, such as `limit=10` in:

```text
/v1/events/recent?limit=10
```

The GET Voodoo callback route treats query parameters as callback payload data.
It still requires its configured credential in a header.

### `curl`

A command-line HTTP client used throughout the documentation. It makes the
method, URL, headers, and body visible, which is useful while learning or
troubleshooting.

`--fail-with-body` makes curl report HTTP failures while preserving the server's
useful response body.

### FastAPI

The Python web framework used to define this adapter's routes, request models,
middleware, error handlers, and generated API documentation.

### Uvicorn

The server process that runs the FastAPI application and listens on the
configured host and port. `server.py` and `voodoo-qbo serve` both start Uvicorn.

### OpenAPI

A machine-readable description of an HTTP API. FastAPI serves it at
`/openapi.json` and renders interactive documentation at `/docs`. A generated
copy is committed as `docs/openapi.json`.

## QuickBooks connection and delivery

### Intuit developer application

Configuration created in Intuit's developer portal. It supplies the client ID,
client secret, allowed redirect URI, scopes, environment, and webhook settings
used by this adapter.

The sandbox and production environments use separate credentials and tokens.

### Realm ID

Intuit's stable identifier for one QuickBooks company. It is returned during
OAuth authorization and appears on webhook events and API paths.

`QBO_ALLOWED_REALMS` can restrict production processing to an explicit set of
company IDs. In `item_locations.csv`, `realm_id=*` is a wildcard fallback; an
exact realm row has higher priority.

### OAuth 2.0

The protocol used to authorize this adapter to call QuickBooks without storing a
user's QuickBooks password.

The user authorizes a company at Intuit. Intuit returns an authorization code to
the exact configured redirect URI. The adapter exchanges the code for access and
refresh tokens.

### Client ID and client secret

Credentials identifying the Intuit developer application. The client ID is an
identifier; the client secret must be protected as a secret.

They are not the same as the adapter's inbound API key or the Voodoo API key.

### Scope

The permission category requested during OAuth. This project requests the
QuickBooks Accounting scope.

Scope alone does not guarantee that every entity or field is available; company
configuration, product level, and user permissions still matter.

### Authorization code

A short-lived, one-time value returned by Intuit to the OAuth callback. The
adapter exchanges it for tokens. It should not be logged or reused.

### Redirect URI

The exact adapter URL Intuit calls after a user authorizes a company, for example:

```text
https://adapter.example.com/oauth/qbo/callback
```

The URI configured in Intuit and `QBO_REDIRECT_URI` must match exactly, including
scheme, hostname, port, and path.

### OAuth callback

`GET /oauth/qbo/callback`, the route receiving Intuit's authorization code,
realm ID, and state value. It is not protected by the ordinary inbound API key;
the one-time state value protects the redirect's integrity.

This is different from a Voodoo callback, which reports a device or Order event.

### OAuth state

A random, one-time value connecting the start of an OAuth flow to its callback.
It helps prevent an attacker from substituting an unrelated authorization
response.

This implementation stores the raw state value in SQLite's `oauth_states` table.
A callback consumes and deletes it; expiration makes it invalid, and creation of
a later state removes expired rows. Access and refresh tokens are encrypted; the
state value is not. Treat the SQLite file as sensitive state even though an OAuth
state is not itself a QuickBooks access token.

With default API-key authentication, `/oauth/qbo/connect` must first be fetched
with an `X-API-Key` header. Copy the resulting Intuit `location:` URL into a
browser; typing the protected adapter route directly into the address bar lacks
that header.

### Access token

A time-limited secret used in the `Authorization: Bearer ...` header when the
adapter calls QuickBooks. It is encrypted before storage in this starter.

### Refresh token

A longer-lived secret used to obtain a new access token. Intuit can rotate it,
so the adapter saves the newest returned refresh token. It is also encrypted
before storage.

The `QBO_TOKEN_ENCRYPTION_KEY` must remain available and stable to decrypt stored
tokens.

### Token encryption key / Fernet key

A symmetric encryption key generated by `scripts/generate_fernet_key.py`. The
same key encrypts and decrypts stored QuickBooks access and refresh tokens.

Do not commit it. Back up the key and SQLite state together under the customer's
approved secret and backup controls.

### Webhook

An HTTP notification Intuit sends when a subscribed entity changes. A webhook
identifies the company, entity type, entity ID, operation, and event time. It is
not guaranteed to be the complete current entity.

The adapter validates and queues the notice, then the worker fetches the complete
current entity from QuickBooks.

### HMAC

Hash-based Message Authentication Code. Intuit and this adapter use a shared
webhook verifier token to compute an HMAC-SHA256 value over the exact raw request
body.

If even one byte changes, the expected signature changes. Verification must
happen before reparsing or reformatting JSON.

### `intuit-signature`

The request header carrying Intuit's Base64-encoded webhook HMAC. When
`QBO_WEBHOOK_REQUIRE_SIGNATURE=true`, a missing or incorrect signature returns
HTTP `401`.

### Verifier token

The shared secret used to calculate and verify webhook HMAC signatures. It comes
from the Intuit application configuration and belongs in
`QBO_WEBHOOK_VERIFIER_TOKEN`.

It is not an OAuth client secret, access token, or adapter API key.

### CloudEvents

A standard event-envelope style used by current Intuit webhook examples. This
adapter accepts an array of CloudEvent-like objects with event types such as
`qbo.invoice.created.v1`.

The parser also supports the older `eventNotifications` webhook shape.

### Operation

The kind of change reported or requested: for example `Create`, `Update`,
`Delete`, `Void`, or `Manual`.

Rules list accepted operations. The offline CLI defaults to `Manual`. CDC
processing labels non-deleted records `Update` and deleted records `Delete`;
therefore CDC does not trigger a rule that accepts only `Create`.

### SyncToken

A QuickBooks version value on many entities. It changes when the record changes.
Direct command nonces in this starter include the entity's SyncToken so a later
version can be distinguished from an earlier one.

SyncToken is not an OAuth token.

### Minor version

A QuickBooks API version parameter included on API calls. This project requires
`QBO_MINOR_VERSION` of at least 75 and defaults to 75.

### Change Data Capture (CDC)

A QuickBooks API operation that returns supported records changed after a given
time. The adapter can return the CDC response and optionally enqueue extracted
records.

In this implementation, non-deleted CDC records are enqueued as `Update`, not as
their original historical operation. The default Invoice rule accepts `Create`
and `Manual`, so CDC does not replay its Create behavior. Use CDC with
Update-capable rules or as reconciliation evidence.

## Rules, mapping, and Voodoo actions

### Rule

A named YAML entry in `config/qbo_rules.yaml`. A rule selects:

- whether it is enabled;
- one QuickBooks entity type;
- allowed operations;
- optional status or custom-field conditions;
- an action type;
- inbound or outbound target direction; and
- templates and action options.

Rules are data-driven customization. Changing a display line or operation list
does not require changing Python.

### Rule condition

An additional requirement such as an allowed transaction status or custom-field
value. Conditions make a broad entity notification more specific to the
customer's business decision.

Observe exact values in the customer's sandbox before relying on a condition.

### Template placeholder

Text in braces inside a YAML string, such as `{sku}`, `{qty}`, `{bin}`, or
`{doc_number}`. The mapper replaces it with a value from the QuickBooks entity or
resolved CSV row.

Example:

```yaml
line2: "Pick {qty} from {warehouse}:{bin}"
```

### Item-location map

`config/item_locations.csv`, the customer-owned bridge between a QuickBooks Item
and a physical bin plus Voodoo target.

It is deliberately explicit because QuickBooks does not provide a universal
pick-to-light bin relationship.

### Device ID

The identifier of one exact Voodoo device. A direct command with `device_id`
uses the singular Voodoo device endpoint.

Use it when the hardware relationship is fixed and the mapping owns the precise
device.

### Location Alias

A stable Voodoo-managed name that resolves to a device. A direct command with
`location` uses the plural Voodoo devices endpoint.

Aliases can make hardware replacement easier because the CSV keeps the location
name while the physical assignment changes in Voodoo.

### Outbound and inbound direction

Rule labels used to choose CSV target columns:

- `outbound` uses `device_id`, `location`, and `bin`;
- `inbound` or receiving-like directions prefer `receive_device_id`,
  `receive_location`, and `receive_bin`, falling back to outbound values when an
  override is blank.

### Direct action

One or more independent Voodoo device commands. This is the simplest action for
lighting bins or displaying immediate instructions.

### Low-stock action

A direct visual alert built from a QuickBooks Item's quantity and reorder point,
or a configured threshold. It is an example alert, not a complete replenishment
system.

### Voodoo Order

A higher-level Voodoo object containing items, optionally grouped in shipments.
Use an Order when lifecycle actions and grouped progress are useful.

This sample requires integer `ordered_quantity` values for Orders. Direct display
commands can still show a fractional quantity as text.

### Order actions

Operations on an existing Voodoo Order: `launch`, `abort`, or `delete`. The
disabled Invoice void/delete rule demonstrates deriving a stable Order number
without fetching an entity that may no longer exist.

### Command

A JSON instruction for a Voodoo device or Location Alias. It can include display
lines, quantity, color, sound, duration, barcode, and nonce.

### Callback

A request Voodoo sends to the adapter after a device acknowledgement or Order
business event.

The adapter accepts GET query payloads or POST JSON payloads at
`/v1/callbacks/voodoo`. Authentication is always supplied in headers. A query
string such as `?api_key=...` does not authenticate the request.

### Nonce

A stable correlation value included in a Voodoo command or Order and returned in
a callback. It lets later customer logic identify the originating company,
entity, line, or version.

Do not generate a fresh random nonce for every retry of the same logical action.

### Closed loop

An integration path that receives a result after sending work:

```text
QBO work -> Voodoo action -> Voodoo callback -> local record or customer API
```

The sample records and can forward callbacks. It does not automatically decide
which accounting or inventory transaction a button press should create.

## Reliability and storage

### Side effect

A change outside the current calculation, such as lighting a device, creating an
Order, storing a token, writing a queue job, or forwarding a callback.

Offline mapping has no external side effect. Dry-run Voodoo execution still
writes local event history when it goes through the web service.

### Dry run

`DRY_RUN=true` makes the Voodoo client return the method, URL, and JSON it would
send instead of making the network call.

Dry run protects against Voodoo side effects. It is not an authentication or
privacy boundary: the service can still receive and save inbound data.

### Idempotency

The property that repeating the same logical request does not repeat a completed
side effect. The adapter stores event identities and results in SQLite.

An exact successful duplicate returns the saved result with `duplicate: true`.
Reusing the same key for different content returns a conflict.

### Idempotency key

A stable identifier for one logical action. It may come from an
`X-Idempotency-Key` header, request `event_id`, Intuit event ID, or a deterministic
payload hash.

The same business retry should retain the same key. A new business action needs
a new identity.

### Event key

The adapter's stored form of an event identity, often including a kind prefix.
For example, the normalized sample becomes `commands:manual-demo-1047`.

### Durable queue

A queue stored on disk rather than only in process memory. Intuit webhook notices
are inserted into the SQLite `qbo_jobs` table before the receiver acknowledges
them.

“Durable” means the rows survive an ordinary restart. It does not mean every
crash state is automatically repaired.

### Job

One QuickBooks entity-change notice waiting for or undergoing background
processing. A job stores realm, entity type, entity ID, operation, attempts, and
status.

### Job status

The queue state:

| Status | Meaning |
|---|---|
| `pending` | Ready for its first processing attempt. |
| `retry` | A prior attempt failed and a later attempt is scheduled. |
| `processing` | A worker claimed the job. |
| `succeeded` | The result was saved. |
| `failed` | The maximum attempts were exhausted. |

The worker automatically selects `pending` and due `retry` rows. It does **not**
reclaim a `processing` QBO job after a process crash. An operator must investigate
whether a side effect occurred before deliberately repairing or re-enqueueing
that work.

### Retry

A later attempt after a temporary failure. The QBO worker uses increasing delays
up to a maximum number of attempts.

Retries must preserve stable identities so completed physical work is not blindly
repeated.

### SQLite

An embedded database stored in local files. The default database is
`var/events.sqlite3`, with possible `-wal` and `-shm` companion files while it is
open.

This project stores event payloads/results, QBO jobs, encrypted QBO tokens, and
raw one-time OAuth state values there. Protect the files and backups as business
and security data.

### WAL

Write-Ahead Log, a SQLite mode that uses a companion `-wal` file to improve
concurrent reads and writes. Backups must account for SQLite's active companion
files or use a safe database backup procedure.

### Event history

Rows recording idempotent work and results. Read recent entries through
`/v1/events/recent`.

Event history and the webhook queue are related but separate tables with
different recovery behavior.

### Background worker

A thread inside the service that polls the durable QBO job queue, fetches full
entities, maps them, and executes matched rules.

Set `QBO_WORKER_ENABLED=false` for a quiet first local run. Enable it only when
queued work is ready to be processed.

## Configuration, security, and operations

### Environment variable

A named runtime setting such as `DRY_RUN`, `SERVER_PORT`, or
`QBO_CLIENT_ID`. The application reads environment values and `.env` at startup.

Already-exported shell values take precedence over values in `.env`.

### `.env`

A local text file containing `KEY=value` settings. Copy `.env.example` to `.env`
and edit the copy. `.env` is ignored by Git, but that does not protect it from
other users or backups; restrict its file permissions.

The example TLS paths are blank for local HTTP. A direct-HTTPS deployment sets
both to readable certificate files; configuring only one is invalid.

### Secret

Data that grants access or decrypts protected data: API keys, passwords, bearer
tokens, OAuth client secrets, access/refresh tokens, verifier tokens, Fernet
keys, and TLS private keys.

Do not commit, paste into tickets, or include real secrets in example commands.

### Authentication

Checking who or what is making a request. This service supports independent
authentication groups for ordinary inbound routes and Voodoo callbacks, while
Intuit webhooks use HMAC signatures.

### Authorization

Deciding what an authenticated identity may access. OAuth authorization also
describes the user's consent for this app to access a QuickBooks company.

Authentication and authorization are related but not identical.

### API key

A shared secret sent in a request header. The default ordinary and callback
modes accept `X-API-Key`; they use separate configured values.

Never put the callback API key in the URL query string.

### HTTP Basic authentication

A username and password encoded in the `Authorization` header. The encoding is
not encryption; trusted HTTPS protects it on the network.

### Bearer token

A secret sent as `Authorization: Bearer <token>`. Anyone possessing a static
bearer token can present it, so protect and rotate it like an API key.

An OAuth access token is also a kind of bearer token, but the adapter's static
inbound bearer mode and QuickBooks OAuth tokens serve different connections.

### TLS and HTTPS

TLS encrypts and authenticates HTTP traffic; an HTTP connection protected by TLS
uses `https://`.

For local learning, both TLS file settings can be blank and the listener uses
plain HTTP on `127.0.0.1`. Production webhooks and OAuth redirects should use an
approved, externally reachable HTTPS design.

### Certificate and private key

Files used when Uvicorn terminates TLS directly. `TLS_CERT_FILE` and
`TLS_KEY_FILE` must both be blank or both be set. The checked-in template leaves
both blank for the local HTTP walkthrough.

### TLS verification

The outbound client's check that a remote HTTPS certificate is trusted and
matches the intended host. Keep `QBO_VERIFY_TLS`, `VOODOO_VERIFY_TLS`, and
`FEEDBACK_VERIFY_TLS` enabled outside an explicitly isolated lab.

### Trust boundary

A place where data or control crosses between independently secured components.
This adapter has several: caller to adapter, Intuit webhook to adapter, adapter
to QuickBooks, adapter to Voodoo, Voodoo callback to adapter, and optional
adapter-to-customer feedback.

Use separate credentials for separate boundaries.

### Health check

`GET /healthz`, a public route answering whether the process can respond. It does
not prove that OAuth, webhooks, or live Voodoo calls are configured.

### Readiness check

`GET /readyz`, a public sanitized summary of loaded rules, item rows, dry-run
state, connection count, and several configuration flags.

Readiness in this starter requires Voodoo readiness (a key or dry run), at least
one loaded rule, and at least one item-map row. It does not require a connected
QuickBooks company.

### Log

A timestamped record emitted while the process runs. The default local file is
`var/voodoo-qbo.log`, in addition to console output.

`LOG_PAYLOADS=false` avoids deliberate full-payload log entries. Errors and
identifiers can still be sensitive, and SQLite stores business payloads
separately.

### systemd

The Linux service manager used by the Ubuntu deployment example to run the
adapter as a persistent service, restart it according to policy, and collect
service status.

systemd restarting the process does not automatically reclaim a QBO queue job
that was already marked `processing`.

### Interactive API documentation

The browser page at `/docs`, generated by FastAPI. It shows routes and models and
can submit requests. Protected routes still require their configured headers.

## A compact translation of common messages

| Message or observation | Plain-language interpretation |
|---|---|
| `voodoo-qbo: command not found` | The virtual environment is inactive or the local package was not installed with `pip install -e .`. |
| `missing or invalid API key` | The request did not include the credential selected for that route's trust boundary. |
| `the selected rule is disabled or did not match` | Rule name, enabled flag, entity, operation, status, or custom-field condition excluded it. |
| `all transaction lines were unmapped` | No positive item line resolved through an enabled CSV row. |
| `use either device_id or location, not both` | One command resolved two targets; choose exactly one. |
| `duplicate: true` | A saved successful result was replayed instead of executing the action again. |
| `409 Conflict` | The same identity describes different content, or matching work is currently processing. |
| CDC returned records but the default Invoice rule did not run | CDC enqueued them as `Update`; the default Invoice rule accepts `Create` and `Manual`. |
| A QBO job remains `processing` after restart | The current queue does not auto-reclaim crash-stranded jobs; investigate before repair/re-enqueue. |
| The browser gets `401` at `/oauth/qbo/connect` | Default API-key auth requires first fetching the 307 redirect with a header. |
| A callback URL containing `?api_key=` gets `401` | Callback credentials are accepted in headers, not query parameters. |

## Related guides

- [Getting Started](GETTING_STARTED.md) uses these terms in one safe walkthrough.
- [Code Tour](CODE_TOUR.md) connects the vocabulary to source files.
- [Architecture](ARCHITECTURE.md) explains the system boundaries.
- [API](API.md) explains the HTTP routes.
- [Troubleshooting](TROUBLESHOOTING.md) interprets common failures.
