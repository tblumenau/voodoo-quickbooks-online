# QuickBooks Online setup: from offline preview to one test device

This guide connects the adapter to a QuickBooks Online (QBO) sandbox in small,
safe stages. You do not need a Voodoo device for the first stages. Keep
`DRY_RUN=true` and the adapter will show the Voodoo request it would make without
sending it.

By the end, you will have:

1. previewed a QBO transaction completely offline;
2. created an Intuit developer application;
3. connected one QBO sandbox company through OAuth 2.0;
4. verified a signed webhook reaches the SQLite-backed queue;
5. translated one real sandbox transaction in dry-run mode; and
6. commissioned one non-production Voodoo target when you are ready.

Nothing about the supplied workflow is locked in. Item locations, display text,
colors, timing, transaction type, and optional filters are all editable
configuration.

## A few QBO terms before you begin

| Term | Plain-language meaning |
|---|---|
| Intuit developer application | The registration that gives this adapter permission to request access to QBO companies |
| Sandbox | A safe QBO test company with separate credentials and data from production |
| Realm ID | Intuit's stable identifier for one QBO company |
| OAuth 2.0 | The browser-based permission flow that gives the adapter tokens without collecting a QBO user's password |
| Client ID / client secret | Credentials identifying the Intuit developer application during OAuth |
| Redirect URI | Exact public HTTPS address where Intuit returns the browser after approval |
| Access token | Short-lived credential used for QBO Accounting API requests |
| Refresh token | Longer-lived credential used to obtain another access token |
| Webhook | A small notification Intuit sends when a subscribed QBO entity changes |
| Verifier token | Separate secret used to verify an Intuit webhook signature; it is not the OAuth client secret |
| Entity | A QBO object such as Invoice, SalesReceipt, Estimate, PurchaseOrder, or Item |
| SyncToken | QBO's version identifier for an entity |

The adapter stores access and refresh tokens encrypted in SQLite. It never needs
the QBO user's password.

## Before you start

For the offline and local stages, you need:

- Python 3.11 or newer and the project dependencies installed;
- a terminal in the repository root; and
- `curl` for local HTTP checks.

For the QBO sandbox stage, you additionally need:

- access to an Intuit developer account and QBO sandbox company;
- permission to create/configure an Intuit app;
- a public HTTPS hostname that reaches this adapter for OAuth callbacks and
  webhooks; and
- a plan for which QBO transaction really releases physical work.

A real Voodoo API key and device are optional until the final commissioning
stage.

Use the official Intuit links collected in [References](REFERENCES.md) while
creating the app. Dashboard labels can evolve, but the required values and URLs
below remain the integration contract.

## Stage 0: choose the real warehouse signal

Talk through the physical process before enabling a webhook rule. The question
is:

> Which QBO change means an operator should act now?

Common starting points:

| QBO change | Possible workflow | Important check |
|---|---|---|
| Invoice created | Pick Invoice items | Some companies create Invoices after shipping, not before |
| Sales Receipt created | Pick counter/direct-sale items | Confirm creation reliably releases fulfillment |
| Estimate accepted | Pre-pick | Confirm the exact API status or custom field in the sandbox |
| Purchase Order created/updated | Guide putaway/receiving | A PO update does not by itself prove goods arrived |
| Item updated | Low-stock alert | Decide whether every low update or one threshold crossing should alert |

The supplied default uses Invoice Create because it is easy to demonstrate, not
because it is universal. [Workflow recipes](WORKFLOWS.md) shows how small the
alternatives are.

Write down three decisions:

1. entity and operation;
2. direct lights or one Voodoo Order; and
3. what to do with an unmapped line.

Those decisions become visible YAML rather than hidden assumptions.

## Stage 1: prove the mapping offline

Create a safe local configuration:

```bash
cp .env.example .env
chmod 600 .env
```

The template intentionally uses:

```env
SERVER_HOST=127.0.0.1
TLS_CERT_FILE=
TLS_KEY_FILE=
DRY_RUN=true
VOODOO_API_KEY=
QBO_ENVIRONMENT=sandbox
```

Preview the supplied Invoice:

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

This command reads local JSON, YAML, and CSV only. It does not contact Intuit,
QBO, Voodoo, or the local web service.

A successful result has `"mode": "direct"` and commands for the sample Item IDs
`101` and `102`. Check that each command has exactly one `device_id` or
`location`, plus recognizable display lines.

If every line is unmapped, compare the entity's `ItemRef.value` with
`config/item_locations.csv`. [Item mapping](ITEM_MAPPING.md) walks through each
column and matching priority.

## Stage 2: run the local API without TLS or external calls

Start the service:

```bash
python server.py
```

The blank TLS paths mean local HTTP is expected:

```text
http://127.0.0.1:8443
```

In another terminal:

```bash
curl --silent --show-error http://127.0.0.1:8443/healthz
curl --silent --show-error http://127.0.0.1:8443/readyz
```

Expected health output resembles:

```json
{"status":"ok","time":"2026-07-15T14:30:00+00:00"}
```

Readiness should report `voodoo_configured: true` because `DRY_RUN=true`, along
with one or more rules and map rows. QBO OAuth/webhook readiness can remain false
until the next stages. `/readyz` is a configuration summary, not proof that a
remote account is connected.

The interactive local API is at:

```text
http://127.0.0.1:8443/docs
```

The full runtime-setting reference is [Configuration](CONFIGURATION.md).

## Stage 3: create the Intuit developer application

In the Intuit Developer portal, create an application that can access the
QuickBooks Online Accounting scope:

```text
com.intuit.quickbooks.accounting
```

Keep sandbox and production values clearly separated. Record these sandbox app
values in an approved secret store while setting up:

- client ID;
- client secret;
- webhook verifier token; and
- registered redirect URI.

The verifier token signs webhooks. The client secret authenticates OAuth token
requests. They protect different boundaries and should not be reused.

### Choose the public URL

Intuit must reach the callback and webhook over publicly trusted HTTPS. Suppose
the approved hostname is:

```text
https://qbo-voodoo.example.com
```

Then the two adapter URLs are:

```text
OAuth redirect: https://qbo-voodoo.example.com/oauth/qbo/callback
Webhook:        https://qbo-voodoo.example.com/v1/qbo/webhooks
```

If the public URL really uses a nonstandard port, include it everywhere:

```text
https://qbo-voodoo.example.com:8443/oauth/qbo/callback
```

The registered redirect URI and `QBO_REDIRECT_URI` must match exactly, including
scheme, hostname, port, path, and trailing-slash choice. A reverse proxy may use
public port 443 while forwarding to local `127.0.0.1:8443`; in that design the
registered URI uses the public URL, not the private listener.

Do not expose placeholder API keys merely to obtain a public URL. Replace local
credentials first and use the reviewed TLS/reverse-proxy path described in
[Ubuntu deployment](DEPLOYMENT_UBUNTU.md).

## Stage 4: add the QBO sandbox settings

Generate a Fernet encryption key:

```bash
python scripts/generate_fernet_key.py
```

Copy the complete output into `.env`, then set the sandbox app values:

```env
QBO_ENVIRONMENT=sandbox
QBO_CLIENT_ID=replace-with-sandbox-client-id
QBO_CLIENT_SECRET=replace-with-sandbox-client-secret
QBO_REDIRECT_URI=https://qbo-voodoo.example.com/oauth/qbo/callback
QBO_WEBHOOK_VERIFIER_TOKEN=replace-with-webhook-verifier-token
QBO_WEBHOOK_REQUIRE_SIGNATURE=true
QBO_TOKEN_ENCRYPTION_KEY=replace-with-generated-fernet-key
DRY_RUN=true
```

Also replace the local inbound/callback keys with independent long random values:

```env
INBOUND_AUTH_TYPE=api_key
INBOUND_API_KEY=replace-with-a-long-random-administrative-key
CALLBACK_AUTH_TYPE=api_key
VOODOO_CALLBACK_API_KEY=replace-with-a-different-long-random-callback-key
```

Keep `VOODOO_API_KEY` blank if no test tenant is needed yet. Dry-run mapping can
still proceed.

Protect `.env` and restart the service after edits:

```bash
chmod 600 .env
```

For production/systemd, credentials belong in the protected environment file,
not a source checkout. Never commit `.env`, tokens, realm IDs, or customer data.

### Why the encryption key matters

Access and refresh tokens are encrypted before SQLite storage. The encryption
key must remain stable across restarts. If the database is restored without the
matching key, its tokens cannot be decrypted. Back up the database and key as
one recovery unit while keeping access to them appropriately separated.

## Stage 5: connect the QBO sandbox company

OAuth begins at the protected adapter route:

```text
GET /oauth/qbo/connect
```

The default inbound authentication is an API-key header. A normal browser
address bar cannot add `X-API-Key`, so first ask the route for its redirect with
`curl`:

```bash
curl --silent --show-error \
  --dump-header - \
  --output /dev/null \
  --header 'X-API-Key: replace-with-your-administrative-key' \
  https://qbo-voodoo.example.com/oauth/qbo/connect
```

Expected headers include:

```text
HTTP/1.1 307 Temporary Redirect
location: https://appcenter.intuit.com/connect/oauth2?client_id=...
```

Copy the complete `location` URL into the browser. Do not add `--location` to the
curl command: the browser should perform the interactive Intuit login/company
selection, and the administrative API key should stay at the adapter boundary.

In the browser:

1. sign in to Intuit with an account authorized for the sandbox;
2. select the intended sandbox company;
3. review and approve the requested QBO Accounting access; and
4. allow Intuit to return to the exact adapter callback.

The callback validates a one-use state value, exchanges the authorization code,
encrypts the returned tokens, and responds with nonsecret connection metadata:

```json
{
  "connected": true,
  "realm_id": "123456789012345",
  "environment": "sandbox",
  "access_expires_at": "..."
}
```

Save the realm ID in the deployment record; it is also available from the
protected connection list:

```bash
curl --silent --show-error \
  --header 'X-API-Key: replace-with-your-administrative-key' \
  https://qbo-voodoo.example.com/v1/qbo/connections
```

The response never includes access or refresh token values.

### If the connect route does not redirect

| Evidence | Smallest check |
|---|---|
| HTTP 401 | Confirm the configured inbound auth mode and header/key |
| OAuth configuration error | Fill client ID, client secret, redirect URI, and encryption key |
| Invalid Fernet key during callback | Regenerate/copy the complete key before reconnecting |
| Redirect URI error at Intuit | Compare registered and configured URI character for character |
| Invalid/expired state | Start again at `/oauth/qbo/connect`; state is one-use and time-limited |

## Stage 6: replace sample item locations

Use the connected company's real sandbox Item IDs whenever possible. A QBO
transaction line usually carries the Item ID at `ItemRef.value`.

Replace or extend the synthetic rows in `config/item_locations.csv`:

```csv
realm_id,item_id,sku,item_name,device_id,location,bin,warehouse,receive_device_id,receive_location,receive_bin,barcode,enabled
123456789012345,101,VR-WIDGET-A,Widget A,TEST-DEVICE-001,,A-01-01,TEST,,,,012345678901,true
```

Use the exact sandbox realm instead of `*` when companies need different physical
assignments. A wildcard remains useful for truly shared defaults.

Preview a saved, sanitized real entity after every mapping change. Do not commit
the customer's original transaction JSON; remove names, addresses, prices,
identifiers, and sensitive free text while preserving the field shape needed by
the test.

## Stage 7: configure and test the webhook receiver

In the Intuit application, set the webhook endpoint to:

```text
https://qbo-voodoo.example.com/v1/qbo/webhooks
```

Subscribe only to entities used by enabled rules:

| Enabled recipe | Subscription |
|---|---|
| `invoice_created_direct` or Invoice Order rules | Invoice |
| `sales_receipt_created_direct` | SalesReceipt |
| `accepted_estimate_direct` | Estimate |
| `purchase_order_receiving_direct` | PurchaseOrder |
| `inventory_low_stock_alert` | Item |

The route uses the Intuit signature, not `INBOUND_API_KEY`. It reads the exact raw
body, verifies HMAC-SHA256 with the verifier token, checks the optional realm
allowlist, saves one job per entity change, and returns before calling QBO or
Voodoo.

### Test signature and enqueue locally

For a receiver-only test, you may temporarily set:

```env
QBO_WORKER_ENABLED=false
```

Restart, then export the same test verifier configured in `.env`:

```bash
export QBO_WEBHOOK_VERIFIER_TOKEN='replace-with-your-test-verifier-token'
export BASE_URL='http://127.0.0.1:8443'
examples/curl/simulate_webhook.sh
unset QBO_WEBHOOK_VERIFIER_TOKEN BASE_URL
```

For a public HTTPS test, set `BASE_URL` to the approved public origin. Do not put
real secrets in shared shell history or captured terminal output.

Expected response for the supplied two-event payload resembles:

```json
{
  "accepted": true,
  "events": 2,
  "enqueued": 2,
  "duplicates": 0,
  "discarded": 0
}
```

A repeated identical simulation reports duplicates because event IDs are stable.
If the configured realm allowlist does not contain the synthetic realm, the
events are counted as discarded instead.

Inspect jobs through the protected endpoint:

```bash
curl --silent --show-error \
  --header 'X-API-Key: replace-with-your-administrative-key' \
  'http://127.0.0.1:8443/v1/qbo/jobs/recent?limit=10'
```

The synthetic entity IDs may not exist in the connected sandbox. If the worker
is enabled, the Invoice job can therefore retry and fail its QBO GET. That is
expected for a transport/signature test, not evidence that a real sandbox event
will fail.

Set `QBO_WORKER_ENABLED=true` and restart before the end-to-end test.

## Stage 8: process one real QBO sandbox event in dry run

Before creating the transaction, confirm:

- the intended rule is enabled;
- the Intuit app subscribes to that entity;
- its Item IDs resolve to test CSV rows;
- the connected realm appears in `/v1/qbo/connections`;
- `QBO_ALLOWED_REALMS` is empty or includes that realm; and
- `DRY_RUN=true`.

Create the agreed transaction/status change in the QBO sandbox. Then inspect:

```bash
curl --silent --show-error \
  --header 'X-API-Key: replace-with-your-administrative-key' \
  'https://qbo-voodoo.example.com/v1/qbo/jobs/recent?limit=20'

curl --silent --show-error \
  --header 'X-API-Key: replace-with-your-administrative-key' \
  'https://qbo-voodoo.example.com/v1/events/recent?limit=20'
```

A successful direct result contains a simulated Voodoo response resembling:

```json
{
  "dry_run": true,
  "method": "POST",
  "url": "https://www.voodoodevices.com/api/device/TEST-DEVICE-001/",
  "json": {
    "command": "flash",
    "line1": "VR-WIDGET-A  x2",
    "line2": "TEST:A-01-01"
  }
}
```

Review every line, not only the first:

- correct fixed device or Location Alias;
- intended source/receiving bin;
- quantity and fractional-quantity behavior;
- operator-friendly display text;
- barcode, color, sound, and duration; and
- skipped/unmapped lines.

If no rule matches, compare entity, webhook operation, `enabled`, optional status,
and custom-field filters. If all lines are unmapped, fix the CSV. Both are
ordinary configuration adjustments.

## Stage 9: restrict the approved sandbox realm

After discovering the intended realm ID, set:

```env
QBO_ALLOWED_REALMS=123456789012345
```

Multiple approved companies are comma-separated:

```env
QBO_ALLOWED_REALMS=123456789012345,987654321098765
```

Restart after the change. A correctly signed webhook for another realm receives
HTTP `200` but is counted as discarded and is not queued. This avoids encouraging
Intuit retries for a notification the deployment intentionally refuses.

## Stage 10: commission one Voodoo test target

Only begin this stage after dry-run output is correct.

1. Obtain a Voodoo API key scoped for the approved test tenant.
2. Use one non-production device or Location Alias.
3. Confirm the physical label and CSV target with another reviewer.
4. Set the real key while leaving `DRY_RUN=true`; restart and repeat inspection.
5. Schedule the live test so an unexpected light cannot disrupt warehouse work.
6. Set `DRY_RUN=false`, restart, and trigger one controlled event.
7. Confirm the command, device behavior, job result, and optional callback.
8. Return to `DRY_RUN=true` if any target or display field is uncertain.

```env
VOODOO_API_KEY=replace-with-test-tenant-key
DRY_RUN=false
```

Moving from one test item to more items is just mapping expansion. Validate each
new group in dry run rather than changing the whole catalog at once.

## Stage 11: prepare production separately

Treat production as a separate connection, not a switch applied to sandbox
state.

Production checklist:

- create/use the approved production Intuit app credentials;
- set `QBO_ENVIRONMENT=production`;
- use the exact production redirect/webhook URLs;
- complete a fresh production OAuth flow;
- use a separate protected production environment and preferably separate state
  database from sandbox;
- set exact production `QBO_ALLOWED_REALMS`;
- replace every local/sample credential;
- keep `QBO_WEBHOOK_REQUIRE_SIGNATURE=true`;
- keep QBO/Voodoo/feedback TLS verification enabled;
- keep `LOG_PAYLOADS=false`;
- back up SQLite and the matching encryption key;
- establish terminal-job and stuck-processing-job monitoring;
- document a CDC schedule/watermark only for rules whose operations match its
  `Update`/`Delete` semantics; and
- commission one controlled production target before broad rollout.

Do not copy sandbox token rows into production. Stored connections record their
environment, and sandbox/production API hosts and tokens are not interchangeable.

### CDC is not a generic replay of missed creates

When this sample processes QBO Change Data Capture records, deleted records
become `Delete` jobs and every other record becomes `Update`. The default direct
Invoice rule accepts only `Create` and `Manual`, so CDC will not recreate a missed
Invoice Create for that rule.

Adding `Update` would also cause later Invoice changes to be eligible and may
relight physical work. Define that behavior deliberately, test it in the sandbox,
and keep the last successful CDC watermark in an external scheduler/operations
system.

## Disconnecting and reconnecting

The protected adapter endpoint removes the local encrypted token record:

```bash
curl --request DELETE \
  --header 'X-API-Key: replace-with-your-administrative-key' \
  https://qbo-voodoo.example.com/v1/qbo/connections/123456789012345
```

This does not revoke the user's consent at Intuit. Use the Intuit/QuickBooks app
management interface when full revocation is required.

Reconnect when:

- consent was revoked;
- the refresh token is no longer usable;
- the connected environment was wrong; or
- the encryption key was intentionally replaced and old tokens were removed.

Do not delete the whole SQLite database merely to reconnect; it also contains
job and audit evidence useful for troubleshooting.

## Common setup symptoms

| Symptom | Likely boundary | First safe check |
|---|---|---|
| Local server cannot load certificate | Local `.env` still has TLS paths | Blank both paths for HTTP or supply a real matching pair |
| `/readyz` reports QBO OAuth false | One required OAuth setting is blank | Check client ID, secret, redirect URI, and encryption key |
| Connect route returns 401 | Administrative auth | Use the configured header/mode; default is `X-API-Key` |
| Browser reports redirect mismatch | Intuit app versus `.env` | Compare the complete URI exactly |
| Webhook returns 401 | Signature boundary | Check verifier token, raw body, and `intuit-signature` |
| Webhook returns 200 with `discarded` | Realm allowlist | Add the intended exact realm or confirm discard is correct |
| Job cannot fetch entity | OAuth/environment/entity | Verify realm connection, sandbox/production, and real entity ID |
| Job succeeds but has no commands | Rule/map boundary | Inspect ignored/skipped reason and Item IDs |
| Correct dry run but no live light | Voodoo boundary | Confirm `DRY_RUN`, API key, target, and `/v1/events/recent` |

For evidence-first diagnostics, use [Troubleshooting](TROUBLESHOOTING.md). For
the request and worker journey, use [Architecture](ARCHITECTURE.md). Most setup
issues are isolated to one boundary, so correcting them rarely requires changing
the overall integration design.
