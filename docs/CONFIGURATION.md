# Configuration: the settings you can safely adapt

Configuration is where most customer-specific changes belong. You can change
ports, credentials, item locations, display text, colors, timing, enabled QBO
workflows, and callback forwarding without rewriting the web service.

This guide explains the three editable configuration layers:

| Layer | File | What it controls |
|---|---|---|
| Runtime settings | `.env` | URLs, credentials, safe/live mode, files, timeouts, and worker behavior |
| Workflow rules | `config/qbo_rules.yaml` | Which QBO changes matter and what Voodoo should display or do |
| Item locations | `config/item_locations.csv` | Which QBO item belongs to which bin, device, or Location Alias |

The supplied [`.env.example`](../.env.example) is a safe starting point. After
copying it, the server listens only on your computer, uses local HTTP, and keeps
Voodoo in dry-run mode. You can therefore learn the configuration a piece at a
time.

If terms such as *environment variable*, *realm*, or *Location Alias* are new,
that is fine. Each is explained where it first matters below.

## The safest configuration loop

Use this small loop whenever you adapt the sample:

1. Keep `DRY_RUN=true`.
2. Change one setting, rule, or CSV row.
3. Run an offline mapping preview.
4. Inspect the exact target and display fields.
5. Restart the service because configuration is loaded at startup.
6. Exercise the local API and inspect its dry-run response.
7. Commit a sanitized test case for the new behavior.
8. Use one non-production device before broadening the rollout.

An offline preview is especially safe: it reads a saved JSON file and does not
contact QBO, Intuit, or Voodoo.

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

Look for a result containing `"mode": "direct"` and a `commands` list. Each
command should name exactly one `device_id` or `location`. A shortened example
looks like this:

```json
{
  "mode": "direct",
  "rule": "invoice_created_direct",
  "commands": [
    {
      "device_id": "DEMO-DEVICE-001",
      "command": "flash",
      "line1": "VR-WIDGET-A  x2",
      "line2": "MAIN:A-01-01"
    }
  ]
}
```

The installed `voodoo-qbo ... map` command performs the same preview. The
explicit Python script is convenient when working directly from a checkout.

## Create the local `.env`

From the repository root:

```bash
cp .env.example .env
chmod 600 .env
```

An `.env` file is a list of `NAME=value` settings. Blank values are allowed when
a feature has not been configured yet:

```env
DRY_RUN=true
VOODOO_API_KEY=
```

The application accepts common boolean spellings such as `true`/`false`,
`yes`/`no`, `on`/`off`, and `1`/`0`. Invalid numbers, booleans, authentication
modes, or half-configured TLS pairs stop startup with a focused error instead of
quietly guessing.

Paths such as `config/qbo_rules.yaml` are relative to the process working
directory. Run local commands from the repository root. The supplied systemd
unit sets its production working directory explicitly.

Shell environment variables take precedence over values in `.env`. This is
useful in a deployment platform, but it can surprise a local developer. If a
change appears to be ignored, check for an exported value:

```bash
printenv DRY_RUN
```

Do not print secret-valued variables into a shared terminal log or support
ticket.

## Ready-to-use configuration stages

You do not need to configure every integration boundary at once.

### Stage 1: offline mapping

The copied template already supports offline mapping. Keep:

```env
DRY_RUN=true
QBO_ENVIRONMENT=sandbox
QBO_CLIENT_ID=
QBO_CLIENT_SECRET=
QBO_REDIRECT_URI=
QBO_WEBHOOK_VERIFIER_TOKEN=
QBO_TOKEN_ENCRYPTION_KEY=
FEEDBACK_URL=
```

At this stage, edit only `config/item_locations.csv` and
`config/qbo_rules.yaml`. No network connection is needed.

### Stage 2: local dry-run API

Keep the safe listener and sample local credentials:

```env
SERVER_HOST=127.0.0.1
TLS_CERT_FILE=
TLS_KEY_FILE=
INBOUND_AUTH_TYPE=api_key
INBOUND_API_KEY=local-development-only-change-me
DRY_RUN=true
```

Start the service and use `http`, not `https`:

```bash
python server.py
```

In another terminal:

```bash
curl --silent --show-error http://127.0.0.1:8443/readyz
```

`voodoo_configured` should be `true` because dry-run mode is active. QBO OAuth
and webhook readiness may still be `false`; that is expected at this stage.

### Stage 3: QBO sandbox

Add sandbox client credentials, an exact public callback URL, a webhook verifier
token, and a generated token-encryption key. Keep `DRY_RUN=true` so a real QBO
event is translated without operating a device.

Follow [QuickBooks Online setup](QBO_SETUP.md) for the complete sequence.

### Stage 4: one test device

Set a real `VOODOO_API_KEY`, keep customer production traffic out of scope, and
verify one known item-to-device assignment. Only then set:

```env
DRY_RUN=false
```

Dry-run mode affects outbound Voodoo API calls. It does **not** prevent QBO API
reads, OAuth token exchanges, or feedback forwarding. Keep `FEEDBACK_URL` empty
until forwarding is intentionally being tested.

## Web service settings

| Setting | Default/example | Meaning and safe choice |
|---|---|---|
| `SERVER_HOST` | `127.0.0.1` | Network interface on which the service listens. Localhost is safest for learning and works well behind a reverse proxy. |
| `SERVER_PORT` | `8443` | Listener port, from 1 through 65535. The port does not imply HTTPS by itself. |
| `TLS_CERT_FILE` | blank | Certificate chain used when this Python process terminates HTTPS. Set it together with `TLS_KEY_FILE`. |
| `TLS_KEY_FILE` | blank | Private key matching the certificate. The service account must be able to read it. |
| `MAX_REQUEST_BYTES` | `2000000` | Rejects a request when its declared `Content-Length` exceeds this limit. Keep upstream proxy limits aligned. |
| `LOG_LEVEL` | `INFO` | Standard Python log level such as `DEBUG`, `INFO`, or `WARNING`. |
| `LOG_FILE` | `var/voodoo-qbo.log` | Optional log path. Leave blank to avoid a separate file and rely on process/service logs. |
| `LOG_PAYLOADS` | `false` | Includes callback payloads in logs when enabled. QBO/customer data makes `false` the normal production choice. |

### Local HTTP versus production HTTPS

For the first run, blank TLS paths mean the service speaks HTTP:

```text
http://127.0.0.1:8443
```

Intuit webhooks and OAuth callbacks need a publicly reachable HTTPS URL. A
production deployment can either:

- keep the adapter on `127.0.0.1` and let a reverse proxy manage HTTPS; or
- set both TLS files and let Uvicorn serve HTTPS directly.

The reverse-proxy path often makes certificate renewal and private-key
permissions easier. See [Ubuntu deployment](DEPLOYMENT_UBUNTU.md).

## Authentication settings

The adapter deliberately uses separate credential groups for separate trust
boundaries:

| Boundary | Mode setting | Credential settings |
|---|---|---|
| Administrative `/v1/*` routes and `/oauth/qbo/connect` | `INBOUND_AUTH_TYPE` | `INBOUND_API_KEY`, or username/password, or bearer token |
| `/v1/callbacks/voodoo` | `CALLBACK_AUTH_TYPE` | `VOODOO_CALLBACK_API_KEY`, or callback username/password, or callback bearer token |
| Intuit webhook | `QBO_WEBHOOK_REQUIRE_SIGNATURE` | `QBO_WEBHOOK_VERIFIER_TOKEN` |
| Customer feedback destination | `FEEDBACK_AUTH_TYPE` | The matching `FEEDBACK_*` values |

Supported inbound and callback modes are:

| Mode | Required values | Request form |
|---|---|---|
| `api_key` | matching API key | `X-API-Key: value` header |
| `basic` | username and password | HTTP Basic `Authorization` header |
| `bearer` | bearer token | `Authorization: Bearer value` header |
| `none` | none | No authentication; use only in an isolated lab |

For administrative Basic auth, configure:

```env
INBOUND_AUTH_TYPE=basic
INBOUND_USERNAME=qbo-admin
INBOUND_PASSWORD=replace-with-a-long-random-password
```

For Bearer auth, configure:

```env
INBOUND_AUTH_TYPE=bearer
INBOUND_BEARER_TOKEN=replace-with-a-long-random-token
```

The same pattern applies to `CALLBACK_*`. The callback API-key setting keeps its
historical name `VOODOO_CALLBACK_API_KEY`.

`none` is accepted only by deliberate configuration. It is convenient for a
fully isolated experiment, but API-key mode is nearly as easy and avoids
accidentally carrying an unauthenticated setting into a reachable environment.

## Voodoo settings

| Setting | Purpose |
|---|---|
| `VOODOO_API_BASE_URL` | Base URL ending at the Voodoo API root. A missing trailing slash is added automatically. |
| `VOODOO_API_KEY` | Credential sent to Voodoo. It may be blank while `DRY_RUN=true`. |
| `VOODOO_TIMEOUT_SECONDS` | Maximum wait for a Voodoo HTTP request; must be positive. |
| `VOODOO_VERIFY_TLS` | Verifies the remote HTTPS certificate. Keep `true`. |
| `DRY_RUN` | When `true`, returns the Voodoo method, URL, and JSON instead of making the Voodoo request. |

Dry run is a powerful commissioning tool, but it is not a universal network
off-switch. Use the CLI mapping preview when you need a completely offline
translation.

## Rules, item map, and state

| Setting | Purpose |
|---|---|
| `QBO_RULES_FILE` | YAML file containing QBO-to-Voodoo workflow rules. |
| `QBO_ITEM_MAP_FILE` | CSV file mapping QBO items to bins and Voodoo targets. |
| `STATE_DB` | SQLite file holding OAuth state/tokens, webhook jobs, idempotency records, and audit results. |
| `IDEMPOTENCY_PROCESSING_TIMEOUT_SECONDS` | Age after which an abandoned generic event claim may be retried. |

Both the rule set and item map are loaded when the process starts. After an edit,
run a preview and restart the service.

The SQLite parent directory is created automatically when permissions allow it.
In production, keep the database outside the source checkout and back it up with
the token-encryption key. `IDEMPOTENCY_PROCESSING_TIMEOUT_SECONDS` applies to
generic event claims; it does not repair a QBO webhook job stranded in
`processing` by a process crash. See [Architecture](ARCHITECTURE.md) for this
starter's queue boundary.

Detailed customization guides:

- [Item, bin, and device mapping](ITEM_MAPPING.md)
- [Workflow recipes](WORKFLOWS.md)

## QuickBooks Online settings

| Setting | Purpose |
|---|---|
| `QBO_ENVIRONMENT` | `sandbox` or `production`; chooses the Intuit API host and must match the stored tokens. |
| `QBO_CLIENT_ID` | Public identifier for the Intuit developer application. |
| `QBO_CLIENT_SECRET` | Secret used when exchanging authorization codes and refreshing tokens. |
| `QBO_REDIRECT_URI` | Exact public callback URI registered with Intuit, ending in `/oauth/qbo/callback`. |
| `QBO_WEBHOOK_VERIFIER_TOKEN` | Separate verifier used to validate the `intuit-signature` webhook header. |
| `QBO_WEBHOOK_REQUIRE_SIGNATURE` | Requires a valid Intuit signature. Keep `true` outside an isolated simulation. |
| `QBO_MINOR_VERSION` | QBO Accounting API minor version. The sample requires at least 75. Change only after testing the chosen API behavior. |
| `QBO_TIMEOUT_SECONDS` | Positive timeout for Intuit API requests. |
| `QBO_VERIFY_TLS` | Verifies Intuit HTTPS certificates. Keep `true`. |
| `QBO_TOKEN_ENCRYPTION_KEY` | Fernet key used to encrypt access and refresh tokens in SQLite. |
| `QBO_ALLOWED_REALMS` | Optional comma-separated allowlist of QBO company realm IDs. |

A *realm ID* is Intuit's stable identifier for a QBO company. It is returned by
the OAuth flow and appears in webhook notifications. An empty allowlist accepts
events for every realm; a production list limits processing to explicitly
approved companies.

Generate the encryption key locally:

```bash
python scripts/generate_fernet_key.py
```

Copy the complete output into `QBO_TOKEN_ENCRYPTION_KEY`. Keep it stable across
restarts. A different key cannot decrypt existing token rows. The key and SQLite
database are therefore one backup/restore unit even though they should be stored
with separate access controls.

Sandbox and production use different client credentials, API hosts, and tokens.
Changing `QBO_ENVIRONMENT` does not convert existing connections; complete a new
OAuth flow for the chosen environment.

## Webhook worker settings

| Setting | Purpose |
|---|---|
| `QBO_WORKER_ENABLED` | Starts the in-process background worker when `true`. |
| `QBO_WORKER_POLL_SECONDS` | How long an idle worker waits before looking again. |
| `QBO_WORKER_MAX_ATTEMPTS` | Maximum processing attempts for a claimed job. |
| `QBO_WORKER_RETRY_BASE_SECONDS` | Base for exponential retry delays, capped in code at one hour. |
| `QBO_OAUTH_STATE_TTL_SECONDS` | Lifetime of the one-use OAuth state value; minimum 60 seconds. |
| `QBO_ACCESS_TOKEN_REFRESH_SKEW_SECONDS` | Refreshes an access token this many seconds before expiry. |

With the sample retry values, a repeatedly failing job waits approximately 10,
20, 40, 80, and 160 seconds between its six attempts. Terminal failures remain
available for inspection; they are not replayed forever.

This is an intentionally small deployment model: the HTTP app and worker run in
one Python process and share SQLite. A clean restart resumes pending/retry jobs.
However, the current queue does not reclaim a job left in `processing` if the
process crashes after claiming it. Production designs requiring automatic crash
recovery should add a lease/recovery operation or move the queue to a database or
message broker built for that purpose.

## Feedback forwarding settings

Voodoo callbacks are always accepted and recorded locally when their callback
authentication succeeds. Forwarding is optional and is disabled while
`FEEDBACK_URL` is blank.

| Setting | Purpose |
|---|---|
| `FEEDBACK_URL` | Customer middleware/API endpoint. Blank disables forwarding. |
| `FEEDBACK_BODY_MODE` | `envelope` sends metadata plus payload; `raw` sends only the original payload. |
| `FEEDBACK_AUTH_TYPE` | `none`, `api_key`, `basic`, or `bearer`. |
| `FEEDBACK_USERNAME` / `FEEDBACK_PASSWORD` | Credentials for Basic auth. |
| `FEEDBACK_BEARER_TOKEN` | Credential for Bearer auth. |
| `FEEDBACK_API_KEY_HEADER` / `FEEDBACK_API_KEY` | Header name and value for API-key auth. |
| `FEEDBACK_IDEMPOTENCY_HEADER` | Header carrying the stable callback event key. Blank disables that header. |
| `FEEDBACK_HEADERS_JSON` | JSON object of additional string headers, such as `{"X-Tenant":"warehouse-a"}`. |
| `FEEDBACK_TIMEOUT_SECONDS` | Positive outbound request timeout. |
| `FEEDBACK_VERIFY_TLS` | Verifies the destination certificate. Keep `true`. |

Example API-key forwarding configuration:

```env
FEEDBACK_URL=https://middleware.example.com/voodoo-events
FEEDBACK_BODY_MODE=envelope
FEEDBACK_AUTH_TYPE=api_key
FEEDBACK_API_KEY_HEADER=X-API-Key
FEEDBACK_API_KEY=replace-with-customer-issued-key
```

Dry-run mode does not suppress feedback forwarding. Keep the URL blank until the
customer endpoint is ready to receive test events. See
[Closed-loop feedback](CLOSED_LOOP.md).

## Common changes that do not need Python

| Goal | Smallest change | Preview/restart |
|---|---|---|
| Change text shown on a light | Edit `command.line1` through `line5` in `qbo_rules.yaml` | Preview, then restart |
| Change color, sound, or duration | Edit a rule override or `defaults` | Preview, then restart |
| Move an item to another device | Edit one CSV row | Preview, then restart |
| Use a Location Alias instead of a fixed device | Clear `device_id` and set `location` on the CSV row | Preview, then restart |
| Enable Sales Receipts | Set that rule's `enabled: true` and subscribe to the matching webhook entity | Preview, sandbox test, restart |
| Use a fixed low-stock threshold | Add `threshold: 5` to the low-stock rule | Preview with Item JSON, then restart |
| Keep callbacks locally only | Leave `FEEDBACK_URL` blank | Restart only if changed |
| Change an API key | Replace the matching credential and update its callers together | Restart and test authentication |
| Add a second QBO company | Complete OAuth for it and add realm-specific CSV rows if needed | No rule rewrite required |

Changes to QBO field parsing, allocation across several bins, automatic crash
recovery, or accounting write-back are deliberate Python/integration extensions.
The architecture keeps those boundaries visible so the sample remains easy to
adapt without implying that accounting software is a warehouse management
system.

## Validate before restarting

Run the focused checks from the repository root:

```bash
python scripts/map_qbo_payload.py --env-file .env \
  --entity Invoice --rule invoice_created_direct \
  examples/qbo/invoice.json
python scripts/validate_examples.py
python scripts/check_markdown_links.py
```

For code or schema changes, run the complete suite described in
[Validation](VALIDATION.md). If startup still reports a focused configuration
error, use [Troubleshooting](TROUBLESHOOTING.md); most fixes are one setting or
one indentation/CSV correction rather than a redesign.
