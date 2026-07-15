# Closed-loop feedback: hearing back from Voodoo

Sending a light or Voodoo Order is the outbound half of an integration. A
**callback** is the return trip: Voodoo sends an HTTP request after a device or
business event so the adapter can record what happened and, if desired, pass it
to customer-owned middleware.

You do not need callbacks for the first dry run. Add them after outbound commands
are understood, one small step at a time. The included receiver already handles
authentication, duplicate protection, local history, and optional forwarding,
so adapting it is usually an `.env` change rather than a new web service.

## A one-minute mental model

```text
QBO event -> adapter -> Voodoo command or Order
                 ^             |
                 |             | callback with nonce and result
                 +-------------+
                       |
                       +-> save in SQLite
                       +-> optionally POST to customer middleware
```

The callback is a **return receipt**, not automatically an accounting entry. A
button press may mean picked, acknowledged, short, cancelled, or something
customer-specific. The adapter preserves that event and gives the implementation
team an explicit place to apply the customer's business rule.

## The two callback endpoints

Voodoo can send either form:

```text
POST /v1/callbacks/voodoo
GET  /v1/callbacks/voodoo
```

- `POST` supplies a JSON object in the request body.
- `GET` supplies callback fields as URL query parameters.

Both forms enter the same classification, idempotency, storage, and forwarding
logic. For GET callbacks, known quantity fields are converted from strings to
integers when possible; all other values remain as received.

## Configure a separate callback credential

The sample uses:

```env
CALLBACK_AUTH_TYPE=api_key
VOODOO_CALLBACK_API_KEY=replace-with-a-callback-only-key
```

This credential should differ from:

- `INBOUND_API_KEY`, used by administrators;
- `VOODOO_API_KEY`, used for outbound calls to Voodoo;
- the Intuit client secret;
- the Intuit webhook verifier token; and
- the QBO token-encryption key.

With API-key mode, the callback request may use any one of these headers:

```text
X-API-Key: <callback-key>
X-QBO-Voodoo-Key: <callback-key>
API-KEY: <callback-key>
```

The adapter does **not** read a callback credential from `?api_key=...` or any
other query parameter. If the callback sender cannot add the configured header,
place an authenticating reverse proxy in front of the route or add a carefully
tested authentication mechanism in `auth.py`. Do not put a reusable secret in a
URL: URLs are commonly retained in access logs and browser history.

Supported callback authentication modes are:

| Mode | Settings | Request form |
|---|---|---|
| `api_key` | `VOODOO_CALLBACK_API_KEY` | One supported API-key header. |
| `basic` | `CALLBACK_USERNAME`, `CALLBACK_PASSWORD` | `Authorization: Basic ...`; use TLS because Base64 is not encryption. |
| `bearer` | `CALLBACK_BEARER_TOKEN` | `Authorization: Bearer ...`. |
| `none` | no credential | Only for an explicitly isolated lab listener. |

Changing the mode or credential requires a service restart because settings are
loaded at startup.

## Test a POST callback safely

First set `FEEDBACK_URL=` to a blank value in the environment file and restart the
adapter. Alternatively, point it only at a controlled development receiver whose
effects you understand. Then keep the rest of the adapter in dry-run mode and run:

> **Important:** `DRY_RUN=true` prevents QBO-to-Voodoo actions, but it does not
> disable callback forwarding. `FEEDBACK_URL` controls forwarding independently.
> A blank URL is the safest first callback test.

```bash
curl --request POST \
  --header 'X-API-Key: replace-with-the-callback-key' \
  --header 'Content-Type: application/json' \
  --data @examples/callbacks/device_ack.json \
  http://127.0.0.1:8443/v1/callbacks/voodoo
```

A response resembles:

```json
{
  "accepted": true,
  "duplicate": false,
  "event_key": "voodoo_callback:device:ack:...",
  "event_kind": "device",
  "forward": {
    "enabled": false
  }
}
```

`forward.enabled` is false when `FEEDBACK_URL` is blank. That is a successful
local callback test: the event was accepted and saved, and no customer system
was contacted. If it is true, stop and recheck the environment before sending
more test callbacks.

Send the identical request again. The stored result should come back with
`duplicate: true`. This is a useful, harmless way to see idempotency working.

## Test a GET callback

```bash
curl \
  --header 'X-API-Key: replace-with-the-callback-key' \
  'http://127.0.0.1:8443/v1/callbacks/voodoo?acknack=ack&voodoo_nonce=learning-001&quantity=2'
```

The authentication value stays in the header. The query string contains only
the business fields the receiver should record.

## How callbacks are classified

The current logic intentionally has three easy categories:

| Payload contains | `event_kind` | `event_name` |
|---|---|---|
| `order_event` | `business` | Value of `order_event`, or `unknown` if empty. |
| otherwise `acknack` | `device` | Value of `acknack`, or `unknown` if empty. |
| neither | `unknown` | `unknown`. |

If both keys are present, `order_event` takes precedence. Unknown callbacks are
still recorded, which lets you inspect a new payload shape before deciding how
to support it.

Classification is deliberately small and localized in `process_callback()` in
`app.py`. Adding a new recognized family is a focused change: introduce the
condition, add a synthetic example, and add tests for its event key and replay.

## How a callback finds its original work

Outbound direct commands include a **nonce**, a stable correlation string such
as:

```text
qbo:REALM:Invoice:239:line:1:sync:2
```

That value identifies:

- the QBO company;
- the entity type and ID;
- the transaction line; and
- the QBO `SyncToken` version.

When Voodoo returns `voodoo_nonce` or `nonce`, customer middleware can match the
physical event to its original transaction and line. Voodoo Order, shipment,
and item nonces omit mutable `SyncToken` where the mapper prefers a stable
business identity across Order replacement.

You can change direct-command nonce templates in `config/qbo_rules.yaml`:

```yaml
nonce: "qbo:{realm_id}:Invoice:{entity_id}:line:{line_id}:sync:{sync_token}"
```

Keep enough stable identity to make retries and troubleshooting unambiguous.
Before changing an established format, check any downstream service that parses
it.

## Duplicate protection

The receiver builds an event key from:

```text
callback kind + callback name + nonce + payload hash
```

Including the payload hash means two distinct callback bodies with the same
nonce can both be recorded. Repeating the identical callback returns the stored
successful result rather than forwarding it twice.

If forwarding failed, the event is marked failed. A later identical callback can
claim and try it again. The downstream receiver should also honor the supplied
idempotency header, because a network failure can occur after that service acted
but before this adapter saw its response.

Inspect callback records with:

```bash
curl \
  --header 'X-API-Key: replace-with-your-inbound-key' \
  'http://127.0.0.1:8443/v1/events/recent?limit=20'
```

Callback authentication and history authentication are intentionally separate:
use the callback key to send a callback and the inbound administrative key to
read event history.

## Forward callbacks to customer middleware

Set:

```env
FEEDBACK_URL=https://middleware.example.com/integrations/voodoo/events
FEEDBACK_BODY_MODE=envelope
FEEDBACK_AUTH_TYPE=api_key
FEEDBACK_API_KEY_HEADER=X-API-Key
FEEDBACK_API_KEY=replace-with-middleware-key
FEEDBACK_IDEMPOTENCY_HEADER=X-Idempotency-Key
```

The default `envelope` body is:

```json
{
  "source": "voodoo",
  "event_kind": "device",
  "event_name": "ack",
  "event_key": "voodoo_callback:device:ack:...",
  "received_at": "2026-07-15T14:22:00+00:00",
  "payload": {
    "acknack": "ack",
    "voodoo_nonce": "qbo:REALM:Invoice:239:line:1:sync:2"
  }
}
```

The envelope gives downstream code a consistent outer structure even when
device and Order payloads differ. Set `FEEDBACK_BODY_MODE=raw` when an existing
receiver requires exactly the original callback object.

Supported outbound authentication choices are:

| `FEEDBACK_AUTH_TYPE` | Settings used |
|---|---|
| `none` | No authentication header. |
| `api_key` | Configurable header name and `FEEDBACK_API_KEY`. |
| `basic` | `FEEDBACK_USERNAME` and `FEEDBACK_PASSWORD`. |
| `bearer` | `FEEDBACK_BEARER_TOKEN`. |

You may add static headers as a JSON object:

```env
FEEDBACK_HEADERS_JSON={"X-Customer":"example","X-Source":"voodoo-qbo"}
```

JSON requires double quotes around names and string values. Invalid JSON stops
startup with a clear configuration error, so you can correct it before a live
callback arrives.

## Forwarding success and failure

When `FEEDBACK_URL` is blank, the adapter returns `{"enabled": false}` and keeps
the callback locally.

When forwarding is enabled, a `2xx` downstream response is treated as success
and its status/body are recorded. A timeout, connection error, or non-`2xx`
response becomes an adapter `502` response and a failed event record.

The HTTP client does not automatically retry feedback POSTs. A later repeated
callback or an explicit customer recovery path controls retry, with the stable
idempotency key available to the downstream service.

Start by forwarding to a development endpoint that only logs the envelope. Once
the fields and correlation are correct, add the customer business action behind
that endpoint. This keeps transport testing separate from accounting decisions.

## Why the sample does not update QuickBooks automatically

A device acknowledgement is a physical or operational fact. A QuickBooks write
can affect inventory valuation, tax, revenue recognition, receivables,
purchasing, and audit history. There is no universal safe translation from
`ack` to an accounting mutation.

Typical customer policies include:

- record only an operational audit outside QBO;
- notify a fulfillment, WMS, or ERP service;
- wait for packing or shipping confirmation;
- create or update a QBO transaction after independent validation;
- create a controlled inventory adjustment; or
- take no automated accounting action.

The adapter therefore stops at an optional customer-owned feedback endpoint.
That boundary is an adaptability feature: the same Voodoo callback receiver can
support several policies without baking one customer's accounting rule into the
shared example.

## A safe write-back extension pattern

If the customer chooses QBO write-back, implement it in small verifiable stages:

1. **Observe:** receive the envelope and log a sanitized correlation record.
2. **Validate:** check event kind/name, nonce format, expected entity, quantity,
   company allowlist, and current business state.
3. **Deduplicate:** claim `event_key` in a durable customer-side store.
4. **Read first:** fetch the current QBO entity and its `SyncToken`.
5. **Build explicitly:** construct the specific documented QBO update object.
6. **Dry-run/review:** show the proposed mutation to the implementation team.
7. **Write once:** send it with appropriate permissions and error handling.
8. **Record:** retain Intuit transaction IDs, response metadata, and outcome.

Do not treat a nonce as authorization by itself. The callback credential proves
the sender boundary; the downstream policy decides whether a particular event
is allowed to cause an accounting effect.

## Common changes and their smallest starting point

| Desired change | Where to start |
|---|---|
| Change callback authentication | `CALLBACK_*` settings in `.env`. |
| Forward to a different service | `FEEDBACK_URL` and `FEEDBACK_*` settings. |
| Add a static customer header | `FEEDBACK_HEADERS_JSON`. |
| Change raw versus envelope body | `FEEDBACK_BODY_MODE`. |
| Change a direct command nonce | The rule's `command.nonce` template in `config/qbo_rules.yaml`. |
| Classify a new callback shape | `process_callback()` in `app.py` plus tests and a synthetic example. |
| Change the outgoing envelope | `process_callback()` or `FeedbackClient.forward()`. |
| Perform a QBO/customer business action | Customer middleware behind `FEEDBACK_URL`. |

The simplest useful callback setup is local storage with forwarding disabled.
Once that works, enabling an envelope POST is one configuration change, and the
customer-specific business rule can evolve independently.
