# Intuit webhooks and Change Data Capture

A webhook is a notification one system sends to another when something changes.
In this project, Intuit tells the adapter that a QuickBooks entity changed; the
adapter then fetches the current entity and decides whether an enabled rule
should create Voodoo work.

You can think of a webhook as a doorbell, not the package itself. It tells the
adapter **which company, entity type, and entity ID to look up**. It does not
contain the complete authoritative Invoice, Sales Receipt, Estimate, Purchase
Order, or Item.

## What the webhook path gives you

The included path handles the backend details that are easy to overlook:

- verifies that the request was signed with the Intuit verifier token;
- understands current CloudEvents-style and legacy notification bodies;
- rejects unexpected QuickBooks companies when an allowlist is configured;
- writes each entity change to SQLite before acknowledging it;
- returns quickly without waiting for QBO or Voodoo;
- processes work in a background thread with bounded retries; and
- records job state so you can see what happened.

Most adaptations do not change this machinery. You normally choose webhook
entities in the Intuit dashboard and edit rules in `config/qbo_rules.yaml`.

## The complete request journey

```text
1. Something changes in QuickBooks Online
2. Intuit POSTs a signed notification to /v1/qbo/webhooks
3. The adapter verifies the exact raw request bytes
4. The adapter parses one or more entity references
5. Each new reference is inserted into the SQLite qbo_jobs table
6. The adapter returns HTTP 200 to Intuit
7. The background worker claims a ready job
8. The worker fetches the latest complete entity from QBO
9. Matching YAML rules map it to Voodoo actions
10. The adapter executes or dry-runs those actions and records the result
```

Steps 2 through 6 are deliberately short. If a QBO read is slow or a device API
is temporarily unavailable, Intuit still receives a prompt acknowledgement and
the adapter has a job it can retry.

## Configure the endpoint in Intuit

The webhook URL is:

```text
https://your-public-host:8443/v1/qbo/webhooks
```

Intuit must be able to reach this URL over publicly trusted HTTPS. If Uvicorn
terminates TLS itself, set `TLS_CERT_FILE` and `TLS_KEY_FILE`. If a reverse proxy
terminates TLS, it can forward the request to a private HTTP listener.

Subscribe only to entity types used by enabled rules. The sample rules can use:

- `Invoice`
- `SalesReceipt`
- `Estimate`
- `PurchaseOrder`
- `Item`

Starting with only `Invoice` is perfectly reasonable. Add another subscription
when you enable and test its rule; receiving fewer irrelevant events keeps the
job history easier to understand.

The verifier token in the Intuit developer dashboard goes here:

```env
QBO_WEBHOOK_VERIFIER_TOKEN=replace-with-the-intuit-verifier-token
QBO_WEBHOOK_REQUIRE_SIGNATURE=true
```

The verifier token is not the QBO client secret, an API key, an access token, or
the token-encryption key. Each secret has one job, and keeping them separate
limits the effect of an accidental disclosure.

## How signature verification works

Intuit sends a Base64-encoded HMAC-SHA256 value in the `intuit-signature` header.
In plain language:

1. Intuit combines the verifier token and the exact body bytes with a standard
   cryptographic function.
2. The adapter performs the same calculation.
3. A timing-safe comparison checks whether the two results match.
4. A mismatch returns `401` before JSON processing or queue insertion.

The word **exact** matters. Parsing JSON and serializing it again may change
spaces, key order, or line endings even though the JSON means the same thing.
The adapter therefore reads and verifies `await request.body()` before it calls
the JSON parser.

A reverse proxy must preserve the logical request body. Test the complete public
path after adding or changing a proxy, compression rule, or request filter.

Keep signature verification enabled anywhere except a tightly isolated lab. The
administrative `X-API-Key` is intentionally not used on this route because
Intuit knows the HMAC protocol, not your adapter administration credential.

## The two supported notification shapes

### Current CloudEvents-style array

A shortened event looks like:

```json
[
  {
    "specversion": "1.0",
    "id": "evt-example-001",
    "type": "qbo.invoice.created.v1",
    "time": "2026-07-15T14:00:00Z",
    "intuitaccountid": "123456789012345",
    "intuitentityid": "239"
  }
]
```

The adapter reads:

| Field | Adapter meaning |
|---|---|
| `id` | Preferred stable webhook event identity. |
| `type` | Encodes entity and operation, such as Invoice + Create. |
| `time` | When Intuit says the event occurred. |
| `intuitaccountid` | QBO realm/company ID. |
| `intuitentityid` | Entity ID to fetch from the Accounting API. |

Known operation words such as `created`, `updated`, `deleted`, and `voided` are
normalized to the rule values `Create`, `Update`, `Delete`, and `Void`.

### Legacy `eventNotifications` object

Older examples wrap realm notifications and `dataChangeEvent.entities` in one
JSON object. Legacy events often lack a unique event ID, so the adapter derives a
stable SHA-256 key from company, entity, operation, and timestamp.

Both example shapes are in `examples/qbo/`. Supporting both makes migration and
testing easier, but new Intuit configuration should follow the currently
documented format for the customer's app.

## What a successful acknowledgement means

The endpoint returns a summary such as:

```json
{
  "accepted": true,
  "events": 2,
  "enqueued": 1,
  "duplicates": 1,
  "discarded": 0
}
```

The counters mean:

| Counter | Meaning |
|---|---|
| `events` | Usable entity references parsed from the request. |
| `enqueued` | New jobs inserted into SQLite. |
| `duplicates` | Event keys already present, so no second job was inserted. |
| `discarded` | Valid signed events for realms outside `QBO_ALLOWED_REALMS`. |

HTTP `200` means the notification was verified and handled at the intake
boundary. It does **not** mean a device already lit. Processing happens after the
response, so inspect the job endpoint when debugging physical results.

An allowlisted-out event also contributes to a successful `200`. Intuit sent a
valid request, and retrying it would not change the policy decision. The
`discarded` counter makes that decision visible without creating retry noise.

## Inspect the background queue

Use:

```bash
curl \
  --header 'X-API-Key: replace-with-your-inbound-key' \
  'http://127.0.0.1:8443/v1/qbo/jobs/recent?limit=20'
```

Each row includes the realm, entity, operation, attempt count, status, next
attempt time, result, and last error. Common statuses are:

```text
pending -> processing -> succeeded
                     \-> retry -> processing -> ... -> failed
```

`pending` waits for its first attempt. `retry` waits until `next_attempt_at`.
`failed` means the configured attempt limit was reached and the adapter will not
retry that row automatically.

You can ask the processor to handle one ready row immediately:

```bash
curl --request POST \
  --header 'X-API-Key: replace-with-your-inbound-key' \
  http://127.0.0.1:8443/v1/qbo/jobs/process-one
```

This returns `{"processed": false}` when the queue has no ready job. It is a
commissioning convenience, not a command to bypass a future retry timestamp.

## Retry timing

The worker uses these settings:

```env
QBO_WORKER_ENABLED=true
QBO_WORKER_POLL_SECONDS=0.5
QBO_WORKER_MAX_ATTEMPTS=6
QBO_WORKER_RETRY_BASE_SECONDS=10
```

After an exception, delay grows exponentially:

```text
base, base * 2, base * 4, base * 8, ...
```

The delay is capped at one hour. With the sample base, the first retry waits 10
seconds, then 20, 40, 80, and so on. Bounded retries handle temporary failures
without retrying physical effects forever.

The QBO HTTP client separately performs bounded GET retries for rate limits and
transient server errors. Voodoo POST requests are not blindly retried inside the
HTTP library because repeating a physical side effect needs the adapter's
idempotency and job context.

## Important crash-recovery boundary

SQLite makes a queued `pending` or `retry` job persistent across a normal service
restart. However, the current sample does **not** reclaim a job left with status
`processing` if the Python process crashes after claiming it. The queue selector
only chooses `pending` and `retry` rows.

That means “durable enqueue” is accurate, but full automatic crash recovery is
not. In production you can choose one of these approachable extensions:

- add a startup/lease rule that returns stale `processing` jobs to `retry`;
- move the queue to a message broker or database with explicit leases;
- use CDC or a deliberate manual entity process after checking whether work
  already reached Voodoo; or
- add an operator-approved recovery command that resets only verified rows.

Do not edit a `processing` row casually when a command may already have been
sent. Direct child commands have their own duplicate records, but Order sync and
multi-action sequences do not keep an equally granular ledger for every remote
step.

## Rule selection after a webhook

Before calling QBO, the worker performs a cheap check for any enabled rule with
the notification's entity and operation. Unsupported or irrelevant changes are
marked as ignored without an unnecessary QBO request.

For a potentially relevant event, the worker fetches the latest complete QBO
entity and then evaluates status and custom-field conditions. This ordering is
intentional: conditions should use authoritative current data, not a thin
notification.

Webhook order is not guaranteed. If Create and Update notifications arrive out
of order, both may fetch the same newest entity version. Direct command nonces
include `SyncToken`, helping separate different QBO versions, but a workflow
that must observe every intermediate state needs a purpose-built event source
rather than relying only on QBO webhooks.

Deleted or voided entities may no longer be readable. When every candidate rule
is an `order_actions` cleanup rule, the worker creates the small identity object
needed to derive the stable Voodoo Order number instead of trying a QBO GET.

## Test the webhook safely

The repository includes a signer and synthetic payload. Start the service, then
run:

```bash
export QBO_WEBHOOK_VERIFIER_TOKEN='the-same-value-used-by-the-service'
export BASE_URL='http://127.0.0.1:8443'
examples/curl/simulate_webhook.sh
```

The script signs the exact bytes it sends. A successful intake returns `200` and
an enqueue/duplicate summary.

The synthetic entity ID does not exist in a real QuickBooks company. If the
worker is enabled and its realm is connected, the later QBO fetch will fail and
retry. That failure is expected for an intake-only test. Use a real sandbox
transaction to test the full path.

To test signature calculation directly:

```bash
python scripts/sign_webhook.py \
  'your-verifier-token' \
  examples/qbo/webhook_cloudevents.json
```

Changing even one byte after signing should produce `401`. This is a useful
confirmation that a proxy or test tool is sending the file you think it is.

## Change Data Capture: a reconciliation tool

QuickBooks Change Data Capture (CDC) returns supported entities changed after a
timestamp. It is useful for scheduled comparison, investigation, and recovery
when a webhook may have been missed.

Call:

```text
POST /v1/qbo/cdc/{realm_id}
```

with:

```json
{
  "entities": ["Invoice", "SalesReceipt", "Estimate", "Item", "PurchaseOrder"],
  "changed_since": "2026-07-14T00:00:00Z",
  "process": true
}
```

With `process=false`, the adapter returns QBO's CDC response and does not enqueue
records. With `process=true`, it also enqueues recognized deleted records as
`Delete` and every other returned record as `Update`.

That last detail is important: CDC does not know whether a nondeleted record is
being seen because of a missed Create or a later Update, and this adapter labels
it `Update`. Therefore the default `invoice_created_direct` rule, which accepts
only `Create` and `Manual`, will **not** run for a CDC-recovered Invoice. If CDC
should drive that customer workflow, add `Update` to a reviewed rule or implement
a more specific reconciliation policy. Preview and test the change first to
avoid relighting ordinary updates.

The helper script makes the same call:

```bash
python scripts/reconcile_cdc.py \
  http://127.0.0.1:8443 \
  123456789012345 \
  2026-07-14T00:00:00Z \
  --api-key 'replace-with-your-inbound-key' \
  --process
```

The helper specifically supports `INBOUND_AUTH_TYPE=api_key` and sends
`X-API-Key`. If the deployment uses Basic, bearer, or intentionally disabled
administrative authentication, adapt the helper's small header block or call the
same endpoint with a suitable HTTP client.

The sample does not persist a CDC watermark. A scheduler or operations system
should record the last successful boundary and choose a small overlap that the
customer's idempotency policy can tolerate. Stay inside Intuit's documented CDC
history window.

## Common changes and where to make them

| Desired change | Smallest starting point |
|---|---|
| Subscribe to another already-supported entity | Intuit dashboard plus a tested YAML rule. |
| Accept another operation for a rule | Add it to that rule's `operations` list. |
| Change status or custom-field conditions | Edit the rule in `config/qbo_rules.yaml`. |
| Permit only known companies | Set comma-separated `QBO_ALLOWED_REALMS`. |
| Change retry count or timing | Edit `QBO_WORKER_*` values in `.env`. |
| Add a newly observed CloudEvent operation word | Extend `_operation_from_type()` in `qbo_webhooks.py` and add a parser test. |
| Support a new QBO entity | Add canonicalization/client support, a synthetic example, a rule, mapping behavior, and tests. |
| Add automatic stale-job recovery | Extend the queue lease/state logic in `state.py` with crash-focused tests. |

Start with one sandbox entity and one rule. Once the intake response, QBO fetch,
mapping preview, and dry-run result are all visible, repeating that pattern for
another workflow is a small, understandable change.
