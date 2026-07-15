# Adapter API: a beginner-friendly guide

The adapter is a small web service. Other programs communicate with it by
sending HTTP requests to named URLs called **endpoints**. You do not need to
write another program to try those endpoints: the built-in documentation page
and the `curl` examples in this guide are enough.

The API is intentionally split into small operations. You can preview a mapping
without contacting QuickBooks or Voodoo, inspect recent work without opening the
SQLite database, and connect QuickBooks only when the local examples look right.
That makes it easy to change one part of an integration and test it in isolation.

## Start with the interactive documentation

After starting the service, open:

```text
https://your-host:8443/docs
```

FastAPI calls this page **Swagger UI**. It lists every endpoint, the fields each
request accepts, and the shape of each response. Expand an endpoint, choose
**Try it out**, fill in the values, and choose **Execute**. The page also shows
the equivalent `curl` command, which is useful when you want to automate the
same request later.

For a local server without TLS, use `http://127.0.0.1:8443/docs`. Whether the
URL begins with `http` or `https` depends on the TLS settings in `.env`; the
Python code and endpoint paths are the same either way.

The machine-readable version is [openapi.json](openapi.json). It is generated
from the endpoint and model definitions in `voodoo_quickbooks_online/app.py`
and `voodoo_quickbooks_online/models.py`.

## A request has four approachable parts

Consider this example:

```bash
curl --request GET \
  --header 'X-API-Key: replace-with-your-local-key' \
  http://127.0.0.1:8443/v1/config
```

It contains:

1. **method** — `GET` means read data; `POST` means submit work; `DELETE`
   means remove something;
2. **URL** — the server address followed by an endpoint such as `/v1/config`;
3. **headers** — extra request metadata, including the API key in this example;
4. **body** — JSON data sent with a `POST`; a `GET` usually has no body.

Most responses are JSON. JSON is simply structured text made from objects,
lists, names, strings, numbers, booleans, and `null`. If you can read a Python
dictionary, the shape will look familiar.

## Authentication: which credential goes where

The service keeps four trust boundaries separate:

| Request type | Protection | Setting to change |
|---|---|---|
| Administrative `/v1/*` routes | API key, Basic, bearer, or intentionally `none` | `INBOUND_AUTH_TYPE` and matching `INBOUND_*` values |
| Voodoo callback route | A separate API key, Basic, bearer, or intentionally `none` | `CALLBACK_AUTH_TYPE`; `VOODOO_CALLBACK_API_KEY` for API-key mode, or `CALLBACK_USERNAME`/`CALLBACK_PASSWORD`/`CALLBACK_BEARER_TOKEN` |
| Intuit webhook route | Default-on Intuit HMAC over the exact body; no authentication only when deliberately disabled for an isolated lab | `QBO_WEBHOOK_REQUIRE_SIGNATURE` and `QBO_WEBHOOK_VERIFIER_TOKEN` |
| Intuit OAuth callback | One-time OAuth `state` value | Managed automatically by the adapter |

With the sample `INBOUND_AUTH_TYPE=api_key`, add this header to administrative
requests:

```text
X-API-Key: the-value-from-INBOUND_API_KEY
```

The `X-API-Key` parameters visible in Swagger UI exist to make this header easy
to supply. Authentication is enforced by middleware before the endpoint runs.

The public `/`, `/healthz`, `/readyz`, `/docs`, and `/openapi.json` routes do not
use administrative authentication. Treat the readiness response as operational
information and decide at the reverse proxy or firewall whether it should be
publicly reachable in your environment.

## Safe ways to learn the API

Keep this setting while exploring:

```env
DRY_RUN=true
```

Dry-run mode prevents outbound Voodoo network calls. A command or Order endpoint
still validates, records, and builds the request, then returns a description of
what it *would* send. QuickBooks API calls are separate: `/v1/qbo/map/...` is a
fully offline preview, while `/v1/qbo/entities/.../process` and `/v1/qbo/cdc/...`
do contact QuickBooks and therefore require a connected company.

A comfortable learning order is:

1. call `/healthz`;
2. call `/readyz` and `/v1/config`;
3. preview `examples/qbo/invoice.json` with `/v1/qbo/map/Invoice`;
4. submit a synthetic command to `/v1/commands` while dry-run is enabled;
5. inspect `/v1/events/recent`;
6. connect a QuickBooks sandbox only after those local steps make sense.

## Health and configuration endpoints

| Method | Path | Plain-language purpose |
|---|---|---|
| `GET` | `/` | Identify the running service and point to its docs and health URL. |
| `GET` | `/healthz` | Confirm that the Python process can answer requests. This is a liveness check, not a test of external services. |
| `GET` | `/readyz` | Summarize whether rules, item mappings, credentials, worker mode, and dry-run mode are ready. |
| `GET` | `/v1/config` | Show sanitized rule and mapping information without revealing secret values. |

Try the two health checks first:

```bash
curl http://127.0.0.1:8443/healthz
curl http://127.0.0.1:8443/readyz
```

`/healthz` returns `200` whenever the web process is alive. `/readyz` returns
`503` when the minimum local command configuration is incomplete. Its fields
tell you what to fix, so a `503` during initial setup is useful guidance rather
than a mysterious crash.

The current readiness calculation requires a usable Voodoo configuration (or
dry-run mode), at least one parsed rule, and at least one item-map row. OAuth and
webhook readiness are reported independently because you can use the mapping and
direct-command features before connecting QuickBooks.

## Preview a QuickBooks mapping without side effects

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/qbo/map/{entity_type}` | Convert supplied QuickBooks entity JSON through one rule without calling QuickBooks or Voodoo. |

This is the fastest edit-and-check loop in the project:

```text
edit qbo_rules.yaml or item_locations.csv
        -> call mapping preview
        -> inspect the normalized command or Order
        -> repeat
```

Example:

```bash
curl --request POST \
  --header 'X-API-Key: replace-with-your-local-key' \
  --header 'Content-Type: application/json' \
  --data @examples/qbo/invoice.json \
  'http://127.0.0.1:8443/v1/qbo/map/Invoice?rule=invoice_created_direct&operation=Manual&realm_id=SAMPLE_REALM'
```

The path selects the QBO entity type. Query parameters select the rule,
operation, and realm used for matching:

| Query value | Meaning |
|---|---|
| `rule` | Required name from `config/qbo_rules.yaml`. |
| `operation` | Usually `Manual` for a preview; it must be listed in the rule's `operations`. |
| `realm_id` | Company identifier used by `item_locations.csv`; `SAMPLE_REALM` is convenient for wildcard sample rows. |

If the rule is disabled or a condition does not match, the endpoint returns
`422`. Temporarily enable a copied rule for preview, or use a rule whose
`operations` includes `Manual`. No network request has occurred, so it is safe
to make the change and try again.

## Send normalized Voodoo commands

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/commands` | Send one or more already-normalized device or Location Alias commands. |

Use this endpoint when the caller already knows the exact Voodoo target. It is
also a useful way to learn the outbound side without involving QuickBooks.

```bash
curl --request POST \
  --header 'X-API-Key: replace-with-your-local-key' \
  --header 'X-Idempotency-Key: learning-command-001' \
  --header 'Content-Type: application/json' \
  --data @examples/normalized/device_commands.json \
  http://127.0.0.1:8443/v1/commands
```

The request contains an optional `event_id` and a non-empty `commands` list.
Each command must choose exactly one target:

- `device_id` addresses one physical Voodoo device;
- `location` addresses a Voodoo Location Alias that Voodoo resolves.

Display lines, color, sound, duration, quantity, barcode, QR code, arrow, and
icon are ordinary optional JSON fields. You can remove fields you do not need
or change the display in one request without changing Python.

## Create and control Voodoo Orders

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/orders/sync` | Create an Order, optionally deleting the existing same-numbered Order first and optionally launching it. |
| `POST` | `/v1/orders/{order_number}/launch` | Launch an existing Order. |
| `POST` | `/v1/orders/{order_number}/abort` | Abort an existing Order. |
| `DELETE` | `/v1/orders/{order_number}` | Delete an existing Order; a missing Order is treated as harmless. |

`/v1/orders/sync` accepts this overall shape:

```json
{
  "event_id": "order-example-001",
  "replace_existing": true,
  "launch": false,
  "order": {
    "order_number": "DEMO-1001",
    "shipments": [
      {
        "shipment_number": "SHIP-1001",
        "items": [
          {
            "SKU": "VR-WIDGET-A",
            "ordered_quantity": 2,
            "warehouse_location": "A-01-01"
          }
        ]
      }
    ]
  }
}
```

An Order supplies either top-level `items` or `shipments`, not both. Each item
needs at least one of `name`, `SKU`, or `UPC`, and quantities must be whole
numbers. Pydantic validates these rules before the Voodoo client runs, so a
mistake returns a focused `422` response that you can correct immediately.

The default `replace_existing=true` performs delete-then-create. This makes a
QuickBooks update easy to represent, but it is a business choice rather than a
requirement. Set it to `false` when the customer's Order lifecycle calls for a
different strategy.

## Connect and inspect QuickBooks companies

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/oauth/qbo/connect` | Create a one-time state and return a redirect to Intuit authorization. |
| `GET` | `/oauth/qbo/callback` | Receive Intuit's browser redirect; Intuit calls this automatically. |
| `GET` | `/v1/qbo/connections` | List connected realm IDs and token-expiry metadata, never token values. |
| `DELETE` | `/v1/qbo/connections/{realm_id}` | Delete the adapter's local encrypted token record. |

`/oauth/qbo/connect` is protected by the ordinary inbound authentication. With
the default API-key mode, first fetch the redirect without following it:

```bash
curl --include \
  --header 'X-API-Key: replace-with-your-inbound-key' \
  https://your-host:8443/oauth/qbo/connect
```

Copy the complete Intuit URL from the `Location:` response header into a browser.
An ordinary address-bar request to the adapter cannot supply `X-API-Key` and
therefore returns `401`. After approval, the callback validates the single-use
state, exchanges the code, encrypts the returned tokens, and stores them in
SQLite.

Deleting a connection removes only the local record. It does not revoke consent
inside Intuit. The response includes that reminder so an administrator can
complete full disconnection in the Intuit interface when needed.

See [OAuth](OAUTH.md) for the setup and refresh flow in plain language.

## Receive Intuit webhooks

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/qbo/webhooks` | Verify an Intuit signature by default and durably queue entity-change notifications. |

This endpoint is for Intuit, not for ordinary administrative calls. It does not
use `X-API-Key`. With the safe default
`QBO_WEBHOOK_REQUIRE_SIGNATURE=true`, it verifies the `intuit-signature` header
with the webhook verifier token; the exact raw bytes matter. Setting the switch
false removes authentication from this public route and belongs only in a
tightly isolated local simulation.

A successful response reports:

```json
{
  "accepted": true,
  "events": 2,
  "enqueued": 1,
  "duplicates": 1,
  "discarded": 0
}
```

The endpoint does not fetch QBO data or light a device. It saves jobs and returns
quickly; the background worker handles the slower work. That separation makes
webhook delivery more reliable and gives you a visible job record to inspect.

See [Webhooks and CDC](WEBHOOKS.md) for signatures, formats, retries, and local
simulation.

## Fetch and process one QuickBooks entity now

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/qbo/entities/{realm_id}/{entity_type}/{entity_id}/process` | Fetch the current entity from QBO, map matching rules, and execute the result immediately. |

This administrative endpoint is useful for commissioning or deliberate replay.
Unlike the mapping preview, it contacts QuickBooks and can contact Voodoo when
dry-run mode is off.

```bash
curl --request POST \
  --header 'X-API-Key: replace-with-your-local-key' \
  --header 'X-Idempotency-Key: manual-invoice-239-v1' \
  --header 'Content-Type: application/json' \
  --data '{"rule":"invoice_created_direct","operation":"Manual"}' \
  http://127.0.0.1:8443/v1/qbo/entities/REALM_ID/Invoice/239/process
```

The adapter always fetches the entity itself. You only provide its company,
type, ID, and optional rule. This avoids accidentally processing stale JSON.

## Reconcile changes with Change Data Capture

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/qbo/cdc/{realm_id}` | Ask QBO which supported entities changed after a timestamp and optionally enqueue them. |

Example request body:

```json
{
  "entities": ["Invoice", "SalesReceipt", "Estimate", "Item", "PurchaseOrder"],
  "changed_since": "2026-07-14T00:00:00Z",
  "process": true
}
```

With `process=false`, the response is an inspection-only QBO query result. With
`process=true`, recognized records are also inserted into the same durable queue
used by webhooks. Deleted records are labeled `Delete`; every other CDC record is
labeled `Update`. That means CDC can reconcile an Update-capable rule, but it
does not recreate the original `Create` operation. The default Create/Manual
Invoice rule will not run for a CDC Update unless you deliberately broaden and
test its operations.

## Receive Voodoo callbacks

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/callbacks/voodoo` | Receive a JSON callback body. |
| `GET` | `/v1/callbacks/voodoo` | Receive callback fields as URL query parameters. |

These endpoints use the separate callback authentication settings. The adapter
classifies the payload, creates a stable duplicate-protection key, stores the
event, and optionally forwards it to `FEEDBACK_URL`.

You can test locally with the synthetic payload:

```bash
curl --request POST \
  --header 'X-API-Key: replace-with-the-callback-key' \
  --header 'Content-Type: application/json' \
  --data @examples/callbacks/device_ack.json \
  http://127.0.0.1:8443/v1/callbacks/voodoo
```

The accepted header depends on `CALLBACK_AUTH_TYPE`. For the default API-key
mode, `X-API-Key`, `X-QBO-Voodoo-Key`, and `API-KEY` are recognized.

## Inspect event and job history

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/events/recent?limit=50` | Show recent commands, Orders, callbacks, results, failures, and duplicate state. |
| `GET` | `/v1/qbo/jobs/recent?limit=50` | Show webhook/CDC job status, attempts, next retry, result, and error. |
| `POST` | `/v1/qbo/jobs/process-one` | Ask the job processor to handle one ready job immediately. |

The `limit` may be from 1 through 1000. These are intentionally simple
diagnostic endpoints for an example project; they let a novice see the queue and
idempotency behavior without knowing SQL.

`process-one` returns `{"processed": false}` when no job is ready. That is a
normal empty-queue result, not an error.

## Duplicate protection and `X-Idempotency-Key`

Network clients retry. Webhook senders retry. A worker can stop midway through a
batch. The service therefore treats repeat handling as normal.

For caller-controlled requests, send a stable key:

```text
X-Idempotency-Key: customer-order-1001-version-2
```

If you omit it, the adapter uses `event_id` when present or derives a key from a
stable hash of the request body. The outcomes are:

| Situation | Result |
|---|---|
| First use of key and payload | Work runs and the result is recorded. |
| Same key and same completed payload | Stored result is returned with `duplicate: true`. |
| Same key while the first request is still processing | `409 Conflict`. |
| Same key with different payload | `409 Conflict`; choose a new versioned key. |
| Previous attempt failed | The work may be claimed again and retried. |

For command batches, each child command also has its own derived key. If command
three fails after commands one and two succeed, a retry can reuse the successful
child results instead of relighting them.

Choose keys from stable business identity plus a meaningful version. Avoid a
random new key on every retry, because that removes the protection you wanted.

## Common response codes

| Code | Meaning here | What to do |
|---:|---|---|
| `200` | Request succeeded, was accepted, or returned a stored duplicate result. | Read the JSON result; `ignored` or `dry_run` may still explain a no-action outcome. |
| `307` | OAuth connect generated the one-time Intuit redirect. | Under default API-key auth, copy `Location` from the authenticated curl response into a browser. |
| `400` | The request, webhook JSON, OAuth state, or header could not be understood. | Read `detail`, correct the input, and try again. |
| `401` | Authentication or webhook signature failed. | Check the credential type, value, and header. |
| `409` | An idempotency key conflicts with another payload or in-progress request. | Reuse the original payload or issue a deliberately versioned new key. |
| `413` | Request body exceeds `MAX_REQUEST_BYTES`. | Confirm the body is expected; raise the limit only after reviewing the need. |
| `422` | JSON validation or mapping failed. | The response points to the field or mapping rule to fix. |
| `502` | QBO, Intuit OAuth, Voodoo, or feedback service returned an error. | Inspect the detailed message and recent event/job history. |
| `503` | Readiness or required webhook configuration is incomplete. | Fill in the reported setting and restart if configuration changed. |

An error response is designed to be actionable. Most customization mistakes are
data, YAML, CSV, or environment issues, so you can usually correct a small value
and rerun the same safe preview.

## Where to change API behavior

The API is deliberately layered so common changes stay small:

| Desired change | Best starting point |
|---|---|
| Change which QBO event triggers work | `config/qbo_rules.yaml` |
| Change display text, color, sound, duration, or nonce | A rule's `command` section in `config/qbo_rules.yaml` |
| Change item-to-bin/device assignment | `config/item_locations.csv` |
| Change URLs, credentials, timeouts, dry-run, or auth mode | `.env` using `.env.example` as the guide |
| Add or validate a request field | `voodoo_quickbooks_online/models.py` |
| Add an endpoint or change request orchestration | `voodoo_quickbooks_online/app.py` |
| Change outbound Voodoo HTTP behavior | `voodoo_quickbooks_online/clients.py` |
| Change QBO reads or retry behavior | `voodoo_quickbooks_online/qbo_client.py` |

Start with configuration whenever it can express the change. When Python really
is the right place, the [code tour](CODE_TOUR.md) explains how requests move
through these modules and how to make a focused change safely.
