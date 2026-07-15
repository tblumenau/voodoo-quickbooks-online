# Configure Intuit webhooks

This is the short dashboard-focused checklist. For the request format, signature
math, queue lifecycle, retries, CDC behavior, and crash limitation, read
[Webhooks and CDC](../../docs/WEBHOOKS.md).

You can complete all local mapping exercises before this step. Configure a real
webhook only after the adapter has a stable HTTPS URL and a connected QuickBooks
sandbox company.

## Before opening the Intuit dashboard

Confirm:

- the Intuit application exists and has QBO Accounting scope;
- the sandbox company completed OAuth authorization;
- the adapter's public HTTPS certificate is trusted;
- `/v1/qbo/webhooks` is reachable from the public Internet;
- `.env` contains the verifier token from the same Intuit app;
- `QBO_WEBHOOK_REQUIRE_SIGNATURE=true`; and
- `DRY_RUN=true` while commissioning the downstream action.

Webhooks are delivered for companies connected to the app. The realm allowlist
adds a second local boundary:

```env
QBO_ALLOWED_REALMS=123456789012345
```

Leave it empty only during deliberate setup, then list approved production realm
IDs explicitly.

## Enter the endpoint

Configure:

```text
https://your-public-host:8443/v1/qbo/webhooks
```

The hostname, port, firewall, reverse proxy, and TLS certificate must all describe
the same reachable service. Intuit calls this route directly; it does not use
the adapter's administrative `X-API-Key`.

## Choose entity subscriptions

Subscribe only to entities used by enabled rules:

| Sample rule | Entity subscription |
|---|---|
| `invoice_created_direct` or Invoice Order rules | `Invoice` |
| `sales_receipt_created_direct` | `SalesReceipt` |
| `accepted_estimate_direct` | `Estimate` |
| `purchase_order_receiving_direct` | `PurchaseOrder` |
| `inventory_low_stock_alert` | `Item` |

Starting with Invoice alone keeps the first job history simple. Add another
entity after enabling and previewing its rule.

## Copy the verifier token

The Intuit dashboard's webhook verifier token goes in:

```env
QBO_WEBHOOK_VERIFIER_TOKEN=replace-with-the-verifier-token
```

It is distinct from the Intuit client secret, OAuth tokens, inbound API key, and
Voodoo API key. Restart the service after changing the environment file.

## Test intake before the full business path

The repository includes a synthetic body and matching signer:

```bash
export QBO_WEBHOOK_VERIFIER_TOKEN='the-same-value-used-by-the-service'
export BASE_URL='https://your-public-host:8443'
examples/curl/simulate_webhook.sh
```

A successful response contains counters similar to:

```json
{
  "accepted": true,
  "events": 2,
  "enqueued": 2,
  "duplicates": 0,
  "discarded": 0
}
```

This proves signature, parsing, allowlisting, and queue insertion. The synthetic
entity ID normally does not exist in the connected company, so a later worker
GET can fail; that is expected for an intake-only test.

Inspect jobs with:

```bash
curl --header 'X-API-Key: your-inbound-key' \
  'https://your-public-host:8443/v1/qbo/jobs/recent?limit=20'
```

## Complete an end-to-end sandbox test

1. Keep `DRY_RUN=true`.
2. Create or change one sandbox entity used by an enabled rule.
3. Confirm Intuit receives HTTP `200` from the adapter.
4. Find the job and check its QBO fetch and mapping result.
5. Inspect `/v1/events/recent` for the dry-run Voodoo request.
6. Compare target/display data with the offline preview.
7. Repeat the identical business scenario to understand duplicate/update behavior.

Only after those results are correct should you use a single test device with
dry run disabled.

## Common setup signals

| Symptom | First check |
|---|---|
| `401 invalid signature` | Verifier token, exact body bytes, proxy rewriting, and `intuit-signature`. |
| `503` | Required signature is on but verifier token is blank in the running process. |
| `200` with `discarded` | Realm is not in `QBO_ALLOWED_REALMS`. |
| `200` with `duplicates` | Stable event key already exists; this is normal on retry. |
| `200` but no physical light | Background job, rule, mapping, dry-run, and event history—not webhook intake. |
| No request reaches the service | Public DNS/TLS/firewall/proxy and Intuit subscription/company authorization. |

The [troubleshooting guide](../../docs/TROUBLESHOOTING.md) provides copyable
diagnostic commands for each case.
