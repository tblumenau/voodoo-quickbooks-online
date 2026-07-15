# Security and operations

This adapter sits between accounting data and physical devices, so security is
part of making the integration dependable—not a separate advanced feature. The
sample keeps the important boundaries visible and configurable. You can start
locally with dry-run mode, then strengthen each boundary before exposing it.

This guide explains what the controls protect, where to configure them, and what
the current sample does not solve automatically.

## The trust boundaries

```text
administrator --------> adapter administrative API
Intuit ---------------> signed webhook endpoint
browser + Intuit -----> OAuth callback with one-time state
adapter --------------> QBO API with OAuth access token
adapter --------------> Voodoo API with Voodoo API key
Voodoo ---------------> callback endpoint with callback credential
adapter --------------> optional feedback service with its credential
```

Each arrow crosses a different trust boundary. A useful design rule is: a secret
for one arrow should not automatically grant access across another.

## Secret and sensitive-data inventory

| Value or data | Why it matters | Normal location |
|---|---|---|
| `INBOUND_*` credential | Authorizes administrative API calls and manual actions. | Protected environment/secret store. |
| `CALLBACK_*` credential | Authorizes inbound Voodoo callbacks. | Protected environment/secret store and callback sender. |
| `VOODOO_API_KEY` | Authorizes outbound Voodoo calls and physical effects. | Protected environment/secret store. |
| `QBO_CLIENT_SECRET` | Authenticates the Intuit developer application. | Protected environment/secret store. |
| `QBO_WEBHOOK_VERIFIER_TOKEN` | Verifies that webhook bodies were signed by Intuit. | Protected environment/secret store and Intuit dashboard. |
| `QBO_TOKEN_ENCRYPTION_KEY` | Decrypts QBO tokens stored in SQLite. | Protected environment/secret store; backed up with database. |
| Encrypted access/refresh tokens | Authorize QBO API reads. | SQLite `qbo_tokens` table. |
| `FEEDBACK_*` credential | Authorizes the optional downstream callback POST. | Protected environment/secret store. |
| Item/device mapping | Reveals warehouse layout and device assignments. | Protected configuration source. |
| Event/job payloads and logs | May contain customer, vendor, price, address, inventory, and operational data. | SQLite/log storage with retention controls. |

Never commit real values to Git. `.gitignore` protects common local filenames,
but it is not a substitute for reviewing a change before commit.

## A safe local baseline

For a laptop-only learning exercise:

```env
SERVER_HOST=127.0.0.1
TLS_CERT_FILE=
TLS_KEY_FILE=
DRY_RUN=true
LOG_PAYLOADS=false
QBO_ENVIRONMENT=sandbox
```

Use non-production credentials only if you connect external services. Binding to
loopback keeps placeholder authentication unreachable from other hosts. Local
HTTP is acceptable for that isolated exercise; any network path carrying
credentials or customer data should use trusted TLS.

## Production baseline

Before live physical effects, confirm:

- publicly trusted HTTPS on every public inbound path;
- TLS verification enabled for every outbound HTTPS client;
- a strong administrative auth mode and unique credential;
- a separate strong callback credential;
- Intuit webhook signatures required;
- a stable Fernet key stored outside the source tree;
- production QBO app values and an explicit realm allowlist;
- `DRY_RUN=false` only after target-by-target commissioning;
- `LOG_PAYLOADS=false`;
- an unprivileged service account and restrictive file permissions;
- backup/restore tests for SQLite plus encryption key;
- log and database retention/monitoring;
- alerting on failed/stuck jobs and service health; and
- a documented incident and credential-rotation procedure.

## Administrative authentication

Routes under `/v1/` and `/oauth/qbo/connect` use `INBOUND_AUTH_TYPE`, except for
the separately authenticated webhook/callback boundaries.

Supported modes are:

| Mode | Settings | Notes |
|---|---|---|
| `api_key` | `INBOUND_API_KEY` | Simple shared secret in a recognized API-key header. |
| `basic` | `INBOUND_USERNAME`, `INBOUND_PASSWORD` | Base64 is not encryption; always use TLS. |
| `bearer` | `INBOUND_BEARER_TOKEN` | Static bearer secret, not a JWT verifier. |
| `none` | none | Explicit isolated-lab choice only. |

The static checks use timing-safe comparisons. They do not provide user-level
identity, roles, expiry, revocation lists, or an audit of which human acted. A
production customer needing those features can place an identity-aware gateway
in front or extend `authenticate_headers()` with a reviewed verifier.

Health, readiness, interactive docs, and OpenAPI are not protected by this
middleware. Decide whether a firewall or reverse proxy should restrict them.

## Voodoo callback authentication

Callbacks use `CALLBACK_AUTH_TYPE` and a different credential set. The same four
modes are supported. With API-key mode, recognized headers include `X-API-Key`,
`X-QBO-Voodoo-Key`, and `API-KEY`.

Credentials in URL query parameters are not supported. Avoid adding that pattern
casually because URLs commonly appear in proxy logs and monitoring systems.

## Intuit webhook validation

Set:

```env
QBO_WEBHOOK_REQUIRE_SIGNATURE=true
QBO_WEBHOOK_VERIFIER_TOKEN=replace-with-the-intuit-verifier-token
```

The HMAC-SHA256 calculation uses the exact body bytes and a timing-safe comparison.
Do not parse and reserialize JSON before verification. Configure proxies and
request filters so the application receives the body Intuit signed, then test the
complete public route.

An unexpected realm can still send a correctly signed event. Set
`QBO_ALLOWED_REALMS` after connecting approved production companies. The endpoint
acknowledges but discards a signed event outside the allowlist and reports the
count.

## OAuth state and token protection

OAuth connection attempts create a high-entropy, single-use state value. The
current implementation stores the raw value—not only a hash—in SQLite until it
is consumed or expires. Restrict database access accordingly.

QBO access and refresh tokens are encrypted with Fernet before the store receives
them. Fernet is reversible encryption: anyone with both the database and key can
decrypt tokens. It protects a database copied without the key, but it does not
protect a host where an attacker controls the running process and environment.

Apply normal host hardening, least privilege, patching, secret management, and
access auditing. For higher-assurance deployments, replace local key handling
with a managed secret/key service while preserving the token-store contract.

Back up the database and encryption key as one recovery unit. Losing either
requires reconnecting QBO companies; exposing both may require revocation,
credential rotation, and incident response.

## TLS and certificates

Keep these true:

```env
QBO_VERIFY_TLS=true
VOODOO_VERIFY_TLS=true
FEEDBACK_VERIFY_TLS=true
```

Disabling verification turns certificate errors into a connection that may be
intercepted. Correct the certificate chain, hostname, trust store, or proxy
instead.

For inbound traffic, either Uvicorn loads `TLS_CERT_FILE` and `TLS_KEY_FILE`, or a
trusted reverse proxy terminates TLS. Protect the private key, automate renewal,
and test public certificate expiry and chain validity.

## Request-size limits

`MAX_REQUEST_BYTES` rejects a request with a declared `Content-Length` above the
configured limit. This prevents ordinary oversized bodies from entering route
processing.

It is not a complete denial-of-service defense: a request without a declared
length and all connection/resource limits still depend on the ASGI server,
reverse proxy, firewall, and host. Apply compatible body, header, timeout,
connection, and rate policies at the public edge.

## Payload logging and error data

Keep:

```env
LOG_PAYLOADS=false
```

QBO entities can contain personal, commercial, inventory, and accounting data.
Enable payload logs only for a short approved investigation, restrict the log,
sanitize anything shared, and delete/expire it when the investigation ends.

Remote error bodies may appear in API error detail and logs. They are useful for
diagnosis but can contain request-specific data. Restrict administrative API and
log access; do not post raw errors publicly.

The built-in file logger does not rotate. Configure external rotation/collection
and monitor disk consumption.

## Idempotency and physical side effects

Duplicate protection reduces accidental repeated work, but it does not turn
every multi-step operation into a distributed transaction.

- A top-level event key protects normalized commands and Order requests.
- Direct command batches create child keys, so already successful commands can
  be replayed without relighting after a later command fails.
- Reusing a key with different content returns `409`.
- A successful duplicate returns the stored result.
- Failed records can be attempted again.
- Order delete/create/launch and multi-action sequences do not store a separate
  idempotency ledger for every remote step; a timeout or partial failure needs
  careful reconciliation.

Choose stable versioned business keys and confirm remote state before forcing a
retry after an uncertain network failure.

## Queue failure handling

Webhook jobs use a persistent SQLite table, bounded attempts, exponential
backoff, and a one-hour delay cap. Inspect:

```text
GET /v1/qbo/jobs/recent
GET /v1/events/recent
```

A terminal failed job keeps its last error. Correct the cause, then use a
reviewed manual entity call or CDC policy; the sample does not replay terminal
failures forever.

The current queue also does not reclaim jobs stranded as `processing` after a
process crash. Before recovery, determine whether remote effects may have
occurred. A production queue should add leases/stale-claim recovery or use a
purpose-built shared queue.

## HTTP retries and rate limits

QBO GET requests retry bounded connection, read, HTTP `429`, and transient `5xx`
conditions and honor `Retry-After`. An unexpected QBO `401` causes one forced
token refresh and one request retry.

Voodoo command/Order POSTs and feedback POSTs are not automatically repeated by
the HTTP adapter. The Voodoo client's DELETE method may receive bounded transport
retries because deletion is designed to be repeatable. Repeating other physical
or business side effects requires idempotency and workflow context, so the
durable processing layer makes that decision.

Tune timeouts and retry counts only after measuring customer behavior. Long
timeouts can consume worker capacity; aggressive retries can worsen rate limits.

## SQLite permissions and concurrency

The store uses SQLite WAL mode, a 30-second busy timeout, and a new connection per
operation. Keep the database and its parent directory writable only by the
service account. WAL mode may create `-wal` and `-shm` sidecar files.

SQLite is a pragmatic single-host sample store. If the deployment grows to
multiple processes/hosts or higher volume, replace event/job/token persistence
and refresh coordination with shared services before scaling the web workers.

## Retention and data minimization

The sample retains event and job history and has no automatic pruning. Define a
customer-approved policy for:

- completed command/callback events;
- QBO webhook job payloads/results/errors;
- terminal failures under investigation;
- application and proxy logs;
- backups; and
- OAuth state cleanup.

Do not delete token or active job rows as part of a broad event cleanup. Export
required audit evidence before pruning. Test retention queries and backups on a
copy before using them in production.

## Backups and restoration

Use SQLite's online backup API/tooling or stop the service before filesystem
copying the database and sidecars. Encrypt backups, restrict access, record the
matching Fernet key version, and apply retention.

Test restoration in isolation with:

1. the database and matching encryption key;
2. restrictive ownership/permissions;
3. correct sandbox/production setting;
4. `DRY_RUN=true`;
5. outbound network access disabled until inspection; and
6. health, connection metadata, mapping, and job/event checks.

A backup is not proven until a restore test succeeds.

## Monitoring checklist

Monitor signals that correspond to user-visible work:

- process/service state and restart count;
- `/healthz` and `/readyz`;
- queue age and counts by `pending`, `retry`, `processing`, and `failed`;
- recent outbound/callback failures;
- unexpected duplicate or discarded-event trends;
- OAuth expiry and reconnect failures;
- QBO rate limits and remote transaction IDs;
- callback forwarding failures;
- certificate expiry;
- database/log/backups disk use; and
- a synthetic dry-run or test-device canary appropriate to the customer.

The sample provides diagnostic endpoints but no bundled metrics exporter or
alert manager. Add those at the operations layer without changing mapping logic.

## Credential rotation

Rotate one boundary at a time and keep rollback controlled:

1. identify every sender/receiver using the credential;
2. switch to dry-run or a maintenance window if physical effects are involved;
3. update the authoritative secret source and corresponding peer;
4. restart the adapter when its environment changes;
5. test only that boundary;
6. revoke the previous credential; and
7. record the change without recording the secret.

Rotating `QBO_TOKEN_ENCRYPTION_KEY` is different because existing token ciphertext
uses the old key. Implement decrypt-and-reencrypt migration or reconnect every
realm; simply replacing the key makes current tokens unreadable.

## Incident response outline

If a secret, database, payload, or device-control path may be exposed:

1. stop or isolate live effects when continued processing could cause harm;
2. preserve approved logs and timestamps without spreading sensitive payloads;
3. identify which trust boundary and customer realms/devices are affected;
4. rotate/revoke only relevant credentials, including Intuit consent when needed;
5. restore known-good configuration and verify integrity;
6. reconcile QBO jobs, Voodoo remote state, callbacks, and downstream effects;
7. restart in dry-run/test mode and commission again; and
8. document lessons and add a test/control that prevents recurrence.

Use the private vulnerability-reporting process in [SECURITY.md](../SECURITY.md)
for a software security issue. Never attach live tokens, customer payloads, realm
IDs, or databases to a public issue.

## Common security adaptations

| Customer need | Focused extension |
|---|---|
| Per-user identity and roles | Identity-aware reverse proxy or reviewed auth verifier in `auth.py`. |
| Central secret management | Inject environment values from the customer's secret platform. |
| Managed encryption keys | Replace/localize token cipher and migration while preserving store interfaces. |
| Multi-host deployment | Shared token store, distributed refresh lock, and leased queue. |
| Metrics/alerts | Add sanitized counters around existing route, worker, client, and store boundaries. |
| Data retention automation | Add tested pruning/export that preserves token and active-job tables. |
| Stronger callback sender identity | Mutual TLS or signed callbacks at a gateway/application extension. |

The code is separated so these controls can evolve independently. Start with the
boundary the customer actually needs, retain the safe defaults elsewhere, and
validate the change with synthetic data before exposing it.
