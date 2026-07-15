# Synthetic examples

The files here let you inspect and test the complete translation without using
customer data. They are intentionally fictional: realm IDs, transaction IDs,
items, people, locations, devices, barcodes, and callback values are placeholders.

Synthetic data is a feature. You can edit it freely, commit it safely after
review, and reproduce a mapping or parser result without a live QuickBooks or
Voodoo connection.

## Directory map

| Directory | What it demonstrates |
|---|---|
| `qbo/` | QBO entities, current/legacy webhooks, and a CDC response. |
| `normalized/` | Request shapes already translated for command and Order endpoints. |
| `callbacks/` | Device acknowledgement and Order item-completion feedback. |
| `curl/` | Small shell callers for commands, webhook simulation, and mapping. |

## QBO entity examples

Use these with the offline mapper or `/v1/qbo/map/{entity_type}`:

- `invoice.json`
- `sales_receipt.json`
- `estimate.json`
- `purchase_order.json`
- `item_low_stock.json`

Example:

```bash
voodoo-qbo --env-file .env map \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

This performs no network call. Change one field in a copied JSON file and rerun
the same command to see how transaction extraction or a condition responds.

## Webhook examples

- `webhook_cloudevents.json` is the current array-style notification shape.
- `webhook_legacy.json` is the older `eventNotifications` object shape.
- `cdc_response.json` demonstrates a Change Data Capture response.

Webhook bodies contain entity references rather than a complete transaction. A
real worker fetches the current entity from QBO after durable enqueue.

The simulation script signs the exact bytes in the current webhook file:

First set the same local token in the running service's `.env`, keep the worker
off for an intake-only test, and restart the service:

```env
QBO_WEBHOOK_VERIFIER_TOKEN=local-test-token
QBO_WORKER_ENABLED=false
```

Then run:

```bash
export QBO_WEBHOOK_VERIFIER_TOKEN='local-test-token'
export BASE_URL='http://127.0.0.1:8443'
examples/curl/simulate_webhook.sh
unset QBO_WEBHOOK_VERIFIER_TOKEN BASE_URL
```

The synthetic entity is not expected to exist in a connected company, so this
is primarily an intake/signature/queue test.

## Normalized examples

These are useful when you want to test the Voodoo-facing side without QBO:

```bash
export API_KEY='the-value-from-INBOUND_API_KEY'
export BASE_URL='http://127.0.0.1:8443'
examples/curl/send_commands.sh
unset API_KEY BASE_URL
```

Run that command while the local service is running and keep `DRY_RUN=true`. The
adapter validates and records the request, then shows what it would send.

Mapping output is not identical to the `/v1/commands` request wrapper: mapping
also contains fields such as `mode`, `rule`, and `skipped`. Use the `commands`
list inside the expected `{"event_id": ..., "commands": [...]}` shape rather
than posting the complete mapping object unchanged.

## Callback examples

Post a callback with the callback credential, not the administrative credential:

```bash
curl --request POST \
  --header 'X-API-Key: your-callback-key' \
  --header 'Content-Type: application/json' \
  --data @examples/callbacks/device_ack.json \
  http://127.0.0.1:8443/v1/callbacks/voodoo
```

With `FEEDBACK_URL` blank, success means the event was stored locally and no
downstream service was called.

## Validate examples

```bash
python scripts/validate_examples.py
```

The validator checks selected JSON Schema pairs and parses every JSON file. It
does not prove that a vendor currently supports every field or that a customer's
physical workflow is correct.

## Add a safe example

Prefer creating a new synthetic object from scratch. If you start from a sandbox
capture, replace all customer/company/vendor/person identity, realm/entity IDs,
addresses, prices, account details, item/SKU/barcode values, devices/locations,
URLs, timestamps, nonces, and opaque tokens.

Document whether a payload is synthetic, based on public official documentation,
or captured and sanitized. Add parser/mapping tests and schema validation when it
represents a reusable supported shape.
