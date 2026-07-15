# Troubleshooting: find the smallest useful fix

Most problems in this adapter are a mismatched setting, rule, item ID, URL, or
credential—not a need to rewrite the backend. The service exposes each stage so
you can locate the problem before changing anything.

This guide starts with the symptom you can see, gives a safe check, explains the
evidence, and points to the smallest likely correction.

## A calm diagnostic order

When you are unsure where to begin, check the integration in this order:

```text
process alive
  -> configuration loaded
  -> mapping preview correct
  -> webhook or manual event recorded
  -> QBO job succeeded
  -> Voodoo action event succeeded
  -> callback/feedback succeeded
```

Useful commands for a local HTTP server are:

```bash
curl http://127.0.0.1:8443/healthz
curl http://127.0.0.1:8443/readyz
curl --header 'X-API-Key: your-inbound-key' \
  http://127.0.0.1:8443/v1/config
curl --header 'X-API-Key: your-inbound-key' \
  'http://127.0.0.1:8443/v1/qbo/jobs/recent?limit=20'
curl --header 'X-API-Key: your-inbound-key' \
  'http://127.0.0.1:8443/v1/events/recent?limit=20'
```

Use `https` and the deployed host when TLS is enabled. Replace example keys;
never paste real secrets into shared transcripts or tickets.

## The `voodoo-qbo` command is not found

### Safe check

```bash
which python
python -m pip show voodoo-quickbooks-online
```

### What it means

Installing `requirements-dev.txt` installs libraries such as FastAPI and pytest,
but it does not install this project or create its `voodoo-qbo` console command.
The virtual environment may also be inactive in this terminal.

### Smallest fix

From the repository root:

```bash
source .venv/bin/activate
python -m pip install -e .
```

The `-e` editable install means later Python source changes are used immediately.
Confirm with:

```bash
voodoo-qbo --help
```

If you prefer not to install the command, the offline mapper wrapper works from
the repository root:

```bash
python scripts/map_qbo_payload.py --help
```

## The server fails immediately with a certificate-file error

### Safe check

```bash
rg '^TLS_(CERT|KEY)_FILE' .env
```

### What it means

Uvicorn was asked to load certificate paths that do not exist or are unreadable.
Both TLS settings must be blank, or both must point at real readable files.

### Smallest local fix

For a laptop-only first run:

```env
SERVER_HOST=127.0.0.1
TLS_CERT_FILE=
TLS_KEY_FILE=
```

Restart and use `http://127.0.0.1:8443`. This is suitable for an isolated local
exercise, not public webhook delivery.

### Production fix

Install a publicly trusted certificate and configure both paths, or terminate
TLS at a reverse proxy and leave both adapter TLS settings blank. Check that the
service account can read the key without making it world-readable.

## Startup says an API key or password is required

### Safe check

Compare the authentication section of `.env` with `.env.example`. Do not print
real secret values to a shared screen.

### What it means

Configuration validation fails closed. For example,
`INBOUND_AUTH_TYPE=api_key` requires a non-empty `INBOUND_API_KEY`, and
`CALLBACK_AUTH_TYPE=basic` requires both callback username and password.

### Smallest fix

Supply the credential matching the selected mode, or select another intentional
mode. `none` is only appropriate on an isolated listener while learning.

## `/healthz` cannot be reached

### Safe checks

```bash
python server.py
curl --verbose http://127.0.0.1:8443/healthz
```

For systemd:

```bash
sudo systemctl status voodoo-qbo
sudo journalctl -u voodoo-qbo -n 100 --no-pager
```

### Interpret the evidence

- **Connection refused:** no process is listening on that host/port, or it
  stopped during startup.
- **TLS handshake error:** the client used HTTPS against HTTP, HTTP against
  HTTPS, or the certificate path/trust is wrong.
- **Timeout:** firewall, routing, bind address, or proxy likely blocks the path.
- **JSON `{"status":"ok"}`:** the web process is alive; continue to readiness.

## `/readyz` returns `503`

### Safe check

Read the response body rather than only its status:

```bash
curl --include http://127.0.0.1:8443/readyz
```

### What the fields mean

| Field | Useful interpretation |
|---|---|
| `voodoo_configured` | A Voodoo key exists or `DRY_RUN=true`. |
| `qbo_oauth_configured` | Client ID, secret, redirect URI, and encryption key exist. |
| `qbo_webhook_configured` | A verifier token exists, or signature enforcement was explicitly disabled. |
| `connected_qbo_companies` | Count of local encrypted token records. |
| `enabled_rules` | Number of enabled YAML rules. |
| `item_map_rows` | Loaded CSV rows, including disabled rows. |
| `worker_enabled` | Whether the background thread is configured to start. |
| `dry_run` | Whether Voodoo writes are being previewed. |

The current ready status requires usable Voodoo configuration (or dry run), a
nonempty parsed rules list, and a nonempty item map. OAuth can remain unconfigured
while you explore offline mapping and normalized commands.

Correct the false or empty local prerequisite, restart if a file or environment
value changed, and call readiness again.

## An administrative route returns `401`

### Safe check

```bash
curl --include \
  --header 'X-API-Key: the-value-from-INBOUND_API_KEY' \
  http://127.0.0.1:8443/v1/config
```

### What it means

Administrative routes under `/v1/` and the OAuth connect route use
`INBOUND_AUTH_TYPE`. Three deliberately separate exceptions are:

- `/v1/qbo/webhooks`, which uses Intuit's HMAC signature by default (and is
  unauthenticated only when explicitly placed in isolated-lab unsigned mode);
- `/v1/callbacks/voodoo`, which uses `CALLBACK_AUTH_TYPE`; and
- `/oauth/qbo/callback`, which uses the one-time OAuth state value.

A Voodoo callback credential will not authorize an administrative route.

### Smallest fix

Use the credential and header shape selected by `INBOUND_AUTH_TYPE`. Restart
after changing `.env`. If a reverse proxy adds or removes headers, inspect its
configuration without logging secret contents.

## A Voodoo callback returns `401`

### Safe check

```bash
curl --include --request POST \
  --header 'X-API-Key: the-value-from-VOODOO_CALLBACK_API_KEY' \
  --header 'Content-Type: application/json' \
  --data @examples/callbacks/device_ack.json \
  http://127.0.0.1:8443/v1/callbacks/voodoo
```

### What it means

Callback routes use `CALLBACK_AUTH_TYPE` and their own credentials. Query-string
credentials such as `?api_key=...` are not supported.

### Smallest fix

Configure the sender to use the matching header. If it cannot send headers, use
an authenticating reverse proxy or implement and test a suitable scheme; avoid
putting reusable secrets in URLs.

## Mapping preview says the rule is disabled or did not match

### Safe check

```bash
voodoo-qbo --env-file .env map \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  --operation Manual \
  examples/qbo/invoice.json
```

### Inspect these values

- the rule's `enabled` value is the YAML boolean `true`;
- its `entity` matches the requested entity;
- `operations` contains `Manual` for an offline preview;
- any `statuses` filter matches the entity;
- any custom-field rule matches, including its `missing` policy.

Copying the nearest rule under a new unique name is often clearer than repeatedly
changing the sample. Keep only the conditions the customer actually needs.

## Mapping says every line is unmapped

### Safe check

Open the QBO JSON and `config/item_locations.csv` side by side. For a sales line,
look at `SalesItemLineDetail.ItemRef.value` and `.name`.

### What it means

No enabled CSV row matched the realm plus Item ID, SKU, or name available to the
mapper. In normal transaction mapping, Item ID is the most dependable key. The
default transaction paths do not make an extra Item API read to hydrate SKU, so
use the `ItemRef.value` ID rather than relying on a SKU-only row; see
[Item mapping](ITEM_MAPPING.md) for the optional loader extension.

### Smallest fix

Replace a sample CSV row with the real sandbox Item ID and target, keep
`enabled=true`, and rerun the preview. Use `*` for `realm_id` while learning or
the exact realm for a company-specific assignment.

Remember that the process loads CSV at startup. The command-line preview starts
a new process and sees the edit immediately; a running web service needs restart.

## The wrong bin or device would light

### Immediate safe action

Stop the service or set `DRY_RUN=true` and restart before further live tests.

### Safe investigation

Check the mapping preview's target and source data. Review:

- exact-realm rows versus `*` wildcard rows;
- duplicate Item IDs, SKUs, or names;
- first-row tie breaking;
- `direction: inbound` versus `outbound`;
- receiving target fields;
- both `device_id` and `location` being populated; and
- whether a Voodoo Location Alias points where the team expects.

The matching order is Item ID before SKU before item name, with an exact realm
preferred over a wildcard. Ties at the same score use the earlier CSV row.

Correct one row, rerun the same preview, and commission with one non-production
device before expanding the rollout.

## An inbound map reports both `device_id` and `location`

### What it means

Receiving fields currently fall back independently. For example, an outbound
`device_id` plus only a `receive_location` produces both values during inbound
resolution, which is rejected because a command must choose exactly one target.

### Smallest configuration fix

Keep the outbound and inbound target kind the same for the selected row. Adding a
second row with the same item identity does not solve this case: the resolver
chooses a row from realm/item identity before it considers direction, and equal
matches use the first row. If switching target kinds is a customer requirement,
update `ItemLocationMap.resolve()` so an explicit inbound target suppresses the
other outbound target, then add focused tests before deployment.

## Mapping returns `ignored`

`ignored` is often a correct no-action result, not an error.

Common reasons are:

- all direct-command lines were unmapped and `on_unmapped: skip`;
- an Item's `QtyOnHand` is above the low-stock threshold; or
- the selected business condition does not call for physical work.

Read the `reason` and `skipped` fields. If the outcome matches the customer rule,
no fix is needed. Otherwise adjust the focused mapping row, threshold, or
`on_unmapped` policy and preview again.

## A request returns `422`

### What it means

HTTP `422` normally comes from one of two friendly safety checks:

- Pydantic rejected the request shape before physical work; or
- the mapper could not convert QBO data safely.

### Common examples

- command has neither or both of `device_id` and `location`;
- Order supplies both `items` and `shipments`, or neither;
- Order item lacks `name`, `SKU`, and `UPC`;
- quantity is negative or fractional where a whole number is required;
- rule name is unknown or conditions do not match;
- item mapping is missing or ambiguous.

Read the response `detail`, change only the named field or rule, and repeat in
dry-run or mapping-preview mode.

## A request returns `409 Conflict`

### What it means

The idempotency key is already processing, or the same key was previously used
with different JSON content.

### Smallest fix

- For an in-progress identical request, wait and inspect event history.
- For the same business event, retry with the exact original payload and key.
- For a deliberate new version, choose a new versioned key such as
  `invoice-239-sync-3`.

Do not generate a random key merely to bypass the conflict; first decide whether
repeating the physical action is intended.

## A request returns `413 Request Entity Too Large`

### Safe check

Compare the payload size with `MAX_REQUEST_BYTES` (default 2,000,000 bytes).

### Smallest fix

Confirm you sent the expected file and endpoint. Raise the limit only when the
customer's legitimate payload requires it, then apply compatible limits at the
reverse proxy as well.

## A QBO or Voodoo call returns `502`

### Safe checks

Inspect the response detail, application log, recent QBO jobs, and recent events.
For QBO failures, retain the `intuit_tid` shown in the error for Intuit support.

### Interpret common causes

- DNS/connection/timeout: host networking, URL, firewall, or service availability.
- HTTP `401`: wrong/expired credential or wrong sandbox/production environment.
- HTTP `403`: connected user/app lacks required permission.
- HTTP `404`: wrong realm, entity, Voodoo target, or Order identity.
- HTTP `429`: rate limit; QBO GETs use bounded retry and `Retry-After`.
- HTTP `5xx`: remote service problem; inspect retry state.
- TLS error: certificate trust or verification setting, often at a proxy boundary.

Keep `QBO_VERIFY_TLS=true` and `VOODOO_VERIFY_TLS=true`. Fix certificates and
trust rather than disabling verification in production.

## Webhook returns `401 invalid Intuit webhook signature`

### Safe checks

- confirm `QBO_WEBHOOK_VERIFIER_TOKEN` matches the Intuit dashboard;
- confirm the header is named `intuit-signature`;
- confirm the body was not reformatted after signing;
- test with `scripts/sign_webhook.py`; and
- test through the same public proxy path Intuit uses.

A trailing newline, whitespace change, decompression/recompression, or test tool
that serializes JSON again can change the signed bytes. Sign and send the same
file bytes.

## Webhook returns `503` for verifier configuration

`QBO_WEBHOOK_REQUIRE_SIGNATURE=true` but the verifier token is blank. Add the
real verifier token, restart, and test again. Disabling signature enforcement is
not a production fix.

## Webhook returns `200`, but no light appears

Work through the evidence in order:

1. Read the response counters. `discarded` means realm allowlisting prevented a
   job; `duplicates` means the event was already known.
2. Check `/v1/qbo/jobs/recent` for the entity.
3. Confirm the realm has a local OAuth connection and matches
   `QBO_ALLOWED_REALMS`.
4. Read the job's `status`, `attempts`, `error`, and `result`.
5. Confirm an enabled rule accepts that entity and operation.
6. Check mapping results for skipped/unmapped lines.
7. Confirm whether `DRY_RUN` is true.
8. Inspect `/v1/events/recent` for child-command or Voodoo errors.

An HTTP `200` acknowledges durable intake; it never promises that background
processing already finished.

## A QBO job remains `pending` or `retry`

- Confirm `QBO_WORKER_ENABLED=true` and restart after changing it.
- Check the service thread/process is still running.
- For `retry`, compare `next_attempt_at` with current UTC time.
- Use `/v1/qbo/jobs/process-one` only when the row is ready.
- Read the previous error before increasing retry limits.

Fix the underlying network, OAuth, rule, or mapping problem. Exponential backoff
will try again until `QBO_WORKER_MAX_ATTEMPTS` is reached.

## A QBO job remains `processing` after a crash

The current sample does not automatically reclaim `processing` QBO jobs. Verify
whether any Voodoo work may already have happened before recovery. Then use CDC,
a deliberate manual entity process, or an operator-reviewed database recovery.

For production, add a tested lease/stale-processing recovery design or use an
external queue. Do not simply change every `processing` row to `pending`; Order
operations may have completed partially even if no result was recorded.

## CDC found a record but the Create rule did not run

The adapter enqueues nondeleted CDC records as `Update`, even when CDC is being
used to investigate a missed creation. The default Invoice rule accepts `Create`
and `Manual`, not `Update`.

If the customer wants CDC Updates to trigger the same action, add `Update` to a
reviewed rule and test for unwanted repeats. For finer control, implement a
reconciliation-specific policy rather than broadening the live rule.

## OAuth connect returns `401` in a browser

The default administrative API-key mode requires a header that the browser
address bar does not send. Fetch the one-time redirect first:

```bash
curl --include \
  --header 'X-API-Key: your-inbound-key' \
  https://your-host:8443/oauth/qbo/connect
```

Copy the complete `Location:` value into the browser.

## OAuth state is invalid or expired

Begin again at `/oauth/qbo/connect`. State is single-use and expires after
`QBO_OAUTH_STATE_TTL_SECONDS`; an old callback URL is not reusable. Also confirm
all requests reach the same SQLite database when adapting deployment topology.

## A stored token cannot be decrypted

The running `QBO_TOKEN_ENCRYPTION_KEY` differs from the Fernet key used to store
the token. Restore the original key or delete the local connection and authorize
the QBO company again. Editing encrypted token text cannot recover it.

## QBO still returns `401` after a forced refresh

Check:

- sandbox versus production environment;
- client ID and secret from the same Intuit app;
- realm/company identity;
- user/app consent;
- refresh-token age;
- database and encryption key belonging together; and
- the `intuit_tid` in the error.

When credentials or consent deliberately changed, removing the local connection
and completing OAuth again is usually the cleanest recovery.

## Purchase Order mapping finds no item lines

The sample extracts `ItemBasedExpenseLineDetail`. Account-based expense lines do
not identify an inventory Item target and are ignored. Use item-based PO lines,
or add a reviewed customer mapping that can resolve account-based work without
guessing a physical item.

## Fractional quantity fails in Voodoo Orders mode

Direct commands can display a fractional quantity as text. This sample requires
whole-number `ordered_quantity` values for Voodoo Orders and refuses silent
rounding.

Agree on a unit-of-measure conversion with the customer—such as converting cases
to eaches—then implement and test that explicit conversion. Do not hide inventory
differences with an automatic `round()`.

## Low-stock alert appears at exactly the threshold

This is the implemented behavior: the rule acts when `QtyOnHand` is **at or
below** the configured threshold or QBO `ReorderPoint`. It is ignored only when
on-hand quantity is greater than the threshold.

If the customer means strictly below, change the comparison in
`TransactionMapper._map_low_stock()` and update tests and workflow docs together.

## SQLite says database is locked, read-only, or cannot be opened

### Safe checks

```bash
ls -ld var
ls -l var/events.sqlite3*
```

For systemd, check the service's configured `STATE_DB`, `ReadWritePaths`, and
service-user ownership.

### What it means

The process cannot create the parent directory/file, two incompatible processes
are using the database, or the systemd sandbox does not permit that path.

### Smallest fix

Give only the service user read/write access to the state directory, stop
accidental duplicate service instances, and keep `STATE_DB` under the unit's
writable path. Do not make the database world-writable.

SQLite WAL mode may create `-wal` and `-shm` sidecar files while running. Back up
with SQLite's online backup method or stop the service before copying the group.

## Callback was stored but forwarding failed

Read the callback event's error and verify:

- `FEEDBACK_URL` scheme/host/path;
- outbound DNS/firewall access;
- selected `FEEDBACK_AUTH_TYPE` and matching credential;
- `FEEDBACK_HEADERS_JSON` validity;
- TLS trust;
- downstream timeout and response; and
- whether the downstream service honors the idempotency header.

An identical callback can retry a previously failed event. Confirm downstream
idempotency before forcing repeated delivery after an uncertain timeout.

## Logs are too sparse—or contain too much

This adapter currently emits its own operational messages mainly at `INFO`,
`WARNING`, and `ERROR`; it has no adapter-specific `logger.debug(...)` tracing.
Setting `LOG_LEVEL=DEBUG` may reveal more messages from dependencies, but it does
not automatically provide detailed adapter control-flow logs. If a new workflow
needs safe trace points, add focused `logger.debug(...)` calls that contain
identifiers/state—not secrets or full customer payloads—and cover them in review.

Keep `LOG_PAYLOADS=false` unless a tightly controlled investigation requires
payloads; QBO data may include customer, vendor, address, price, and accounting
information.

The file logger does not rotate logs. Production deployment should provide
logrotate, journald policy, or another retention mechanism and monitor disk use.

## Before asking for help

Collect a sanitized diagnostic bundle without secrets or customer data:

- adapter version;
- environment type (`sandbox` or `production`), not credentials;
- failing endpoint and HTTP status;
- sanitized response `detail`;
- relevant job/event status and timestamps;
- rule name and operation;
- whether dry-run is enabled;
- Python and operating-system versions;
- proxy/systemd involvement; and
- Intuit transaction ID when present.

Remove tokens, API keys, realm IDs, names, addresses, transaction contents,
device IDs, URLs containing private hostnames, and database files. A small
synthetic payload that reproduces the issue is both safer and easier to fix.

If the symptom is not listed, the [architecture guide](ARCHITECTURE.md) shows the
module and state boundaries, while the [code tour](CODE_TOUR.md) points to the
smallest Python extension point.
