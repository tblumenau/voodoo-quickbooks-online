# Getting started: your first safe QuickBooks-to-Voodoo run

This guide is the best place to begin if terms such as *adapter*, *endpoint*,
*OAuth*, or *virtual environment* are new to you. You do not need to understand
the whole backend before trying the project.

The first exercise stays local and in dry-run mode. It translates a synthetic
QuickBooks Invoice, starts the API, and shows the exact requests that would be
sent to Voodoo. It does not need an Intuit developer application, a connected
QuickBooks company, a Voodoo API key, or a physical light.

By the end of the guide you will have:

1. installed the project in an isolated Python environment;
2. created a safe laptop configuration;
3. translated a sample QuickBooks Invoice into two Voodoo commands;
4. made and checked one small display-text customization;
5. run the web service locally;
6. previewed outbound Voodoo calls through HTTP; and
7. identified the two files normally changed for a customer.

If an unfamiliar word appears, use the [glossary](GLOSSARY.md). Nothing in this
starter is a sealed black box: the examples, item/bin relationships, rule
conditions, display text, colors, and targets are meant to be inspected and
adapted.

## The one-minute mental model

The adapter is a translator with a small safety ledger:

```text
QuickBooks entity       editable customer choices       Voodoo action
(Invoice JSON)        -> YAML rule + CSV item map     -> device command JSON
```

The supplied Invoice says that Item `101` has quantity `2`. The CSV says that
Item `101` is in bin `A-01-01` and uses `DEMO-DEVICE-001`. The YAML says how to
format those values on the device display.

For a real webhook flow, the service adds backend safeguards around that
translation:

- HMAC signature verification, enabled by the safe default, checks that the
  webhook uses the configured Intuit verifier token;
- a durable queue acknowledges the notification before slower work begins;
- OAuth tokens authorize the later QuickBooks API read;
- rule matching chooses only an intentionally enabled workflow;
- validation catches malformed targets or quantities;
- idempotency prevents an exact retry from repeating completed work;
- dry-run mode returns the Voodoo request without sending it; and
- SQLite records jobs and results for troubleshooting.

You will exercise the translator, validation, dry run, and event history first.
OAuth and webhooks are separate steps to add after the local path is clear.

## Before you start

You need:

- a Linux, macOS, or similar Bash terminal environment;
- Python 3.11 or newer;
- Python's `venv` and `pip` support;
- permission to create files inside this repository; and
- `curl` for the local HTTP exercise.

Check Python and curl:

```bash
python3 --version
curl --version
```

The Python line should show `3.11` or newer. If `python3` is missing or older,
install an appropriate version with your operating system's package manager
before continuing.

You do **not** need for this guide:

- a QuickBooks login;
- Intuit client credentials;
- a webhook URL;
- a Voodoo API key;
- a public hostname;
- a TLS certificate; or
- `sudo`.

## A quick note about terminal commands

Run commands from the repository root—the directory containing `README.md`,
`pyproject.toml`, `config/`, and `voodoo_quickbooks_online/`.

Confirm the current directory:

```bash
pwd
```

Its final component should be `voodoo-quickbooks-online`.

A line ending in `\` continues on the next line. Copy the complete block. Text
such as `YOUR_LOCAL_KEY` is a placeholder to replace, not a literal value.

This guide shows commands without a leading `$`, so every command block can be
copied directly.

## Step 1: create an isolated Python environment

A Python *virtual environment* is a private directory containing this project's
Python interpreter links, libraries, and commands. It keeps this example's
package versions separate from other projects on the same computer.

Create and activate it:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

Your shell prompt may now begin with `(.venv)`. That is a helpful reminder that
`python`, `pip`, and installed commands refer to this project environment.

Install the project itself in editable mode:

```bash
python -m pip install -e .
```

Then install the development and validation tools:

```bash
python -m pip install -r requirements-dev.txt
```

These are deliberately separate commands. The requirements file installs
libraries such as pytest and Ruff, but it does not register the local
`voodoo-qbo` console command. The editable package install does.

Confirm the command is available:

```bash
voodoo-qbo --help
```

You should see subcommands named `serve`, `map`, and `connections`.

The `-e` means *editable*. Python source changes are visible without reinstalling
after every edit. In a new terminal later, return to the repository and run:

```bash
source .venv/bin/activate
```

Leave the virtual environment at any time with:

```bash
deactivate
```

### If `voodoo-qbo` is not found

Check these in order:

1. Does the prompt show `(.venv)`? If not, activate it.
2. Did `python -m pip install -e .` finish successfully?
3. Does `python -m pip show voodoo-quickbooks-online` display the project?

Running only `make install` or installing only `requirements-dev.txt` is not
enough to register the project command.

## Step 2: create a safe local configuration

The application reads runtime settings from `.env`. The repository provides a
template:

```bash
cp .env.example .env
chmod 600 .env
```

`.env` is your working copy and is ignored by Git. `chmod 600` limits it to your
operating-system user on Unix-like systems because a real copy will eventually
contain secrets.

Open `.env` in your editor and make these first-run changes:

```env
SERVER_HOST=127.0.0.1
TLS_CERT_FILE=
TLS_KEY_FILE=
DRY_RUN=true
QBO_WORKER_ENABLED=false
LOG_PAYLOADS=false
```

Each choice has a practical reason:

| Setting | Why use this value now? |
|---|---|
| `SERVER_HOST=127.0.0.1` | Only programs on this computer can reach the learning server. |
| Both TLS paths blank | Blank means local HTTP; the checked-in template already uses this safe first-run value. |
| `DRY_RUN=true` | Voodoo requests are returned for inspection, not sent. |
| `QBO_WORKER_ENABLED=false` | The background queue stays idle until you intentionally connect QuickBooks. |
| `LOG_PAYLOADS=false` | Full business payloads are not added to ordinary logs. |

> **Keep both TLS paths blank for this exercise.** The checked-in template is
> already local-safe. If you later enter certificate paths, Uvicorn will try to
> open them at startup. TLS certificate and key settings must either both be
> blank or both refer to readable real files.

### Replace the local API keys

The template's `local-...-change-me` values are teaching placeholders, not
secure keys. Generate a random value:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Paste one generated value after:

```env
INBOUND_API_KEY=
```

Generate a different value and paste it after:

```env
VOODOO_CALLBACK_API_KEY=
```

Keeping ordinary callers and Voodoo callbacks on different credentials limits
the effect of one exposed key.

### Generate the QuickBooks token-encryption key

Run:

```bash
python scripts/generate_fernet_key.py
```

Paste the complete output after:

```env
QBO_TOKEN_ENCRYPTION_KEY=
```

This key is not needed to translate the offline sample, but setting a valid key
now avoids carrying a fake value toward the later OAuth exercise. When you do
connect a company, keep the same Fernet key for as long as the stored token rows
must remain readable.

You can leave the Intuit client ID, client secret, redirect URI, webhook token,
and Voodoo API key blank for this local dry run. The exercises below never use
them.

### One configuration precedence detail

Values already exported in the shell take priority over `.env` because the
loader does not overwrite existing environment variables. If an edit appears to
have no effect, check:

```bash
env | grep -E '^(SERVER_|TLS_|DRY_RUN|QBO_|VOODOO_|INBOUND_)'
```

Unset the conflicting value or open a fresh terminal before retrying.

## Step 3: inspect the three inputs to the translation

Before running code, look at the small files that drive the example.

### The synthetic Invoice

Open `examples/qbo/invoice.json`. It contains:

- Invoice ID `239`;
- document number `1047`;
- customer `Acme Distribution`;
- Item `101`, quantity `2`;
- Item `102`, quantity `1`; and
- one subtotal line.

The mapper processes positive-quantity item lines. The subtotal is not a product
line and is ignored.

### The item-to-location CSV

Open `config/item_locations.csv`. Its sample rows say:

| QBO Item | Pick target | Bin |
|---|---|---|
| `101` | exact device `DEMO-DEVICE-001` | `MAIN:A-01-01` |
| `102` | Location Alias `PICK-B-02-03` | `MAIN:B-02-03` |
| `103` | exact device `DEMO-DEVICE-003` | `MAIN:C-04-02` |

The Invoice uses the first two rows. `realm_id=*` means the row is a fallback for
any company. In a real multi-company deployment, a realm-specific row can
override the wildcard mapping.

Exactly one target must resolve: `device_id` or `location`. One exact device is
useful for a fixed hardware relationship; a Location Alias lets Voodoo own the
physical device assignment behind a stable location name.

### The workflow rule

Open `config/qbo_rules.yaml` and find `invoice_created_direct`. Important values
are:

```yaml
enabled: true
entity: Invoice
operations: [Create, Manual]
action: direct
direction: outbound
```

The CLI uses operation `Manual` by default, so the sample matches. A real
Invoice-created webhook uses `Create` and also matches.

The `command` block contains templates such as:

```yaml
line1: "{sku}  x{qty}"
line2: "{warehouse}:{bin}"
line4: "INV {doc_number}"
```

Text in braces is replaced with values from the Invoice and CSV row.

## Step 4: map the sample without starting the server

Run:

```bash
voodoo-qbo --env-file .env map \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

This command:

1. loads `.env` to find the rules and item-map files;
2. reads the saved Invoice JSON;
3. selects the named enabled rule for operation `Manual`;
4. resolves each item through the CSV;
5. renders normalized Voodoo command JSON; and
6. prints it.

It does **not** start FastAPI, access OAuth tokens, call QuickBooks, call Voodoo,
or create the SQLite event database.

The result contains two commands. A shortened copy is:

```json
{
  "commands": [
    {
      "barcode": "012345678901",
      "device_id": "DEMO-DEVICE-001",
      "line1": "VR-WIDGET-A  x2",
      "line2": "MAIN:A-01-01",
      "line3": "Widget A - blue",
      "line4": "INV 1047",
      "quantity": 2
    },
    {
      "location": "PICK-B-02-03",
      "line1": "VR-WIDGET-B  x1",
      "line2": "MAIN:B-02-03",
      "quantity": 1
    }
  ],
  "event_id": "cli-preview",
  "mode": "direct",
  "rule": "invoice_created_direct",
  "skipped": []
}
```

Check these practical questions:

| Output | What to verify |
|---|---|
| `mode` | Is this meant to be independent commands rather than a Voodoo Order? |
| `rule` | Did the intended rule run? |
| number of commands | Did every relevant item line produce one command? |
| `device_id` or `location` | Is each item going to exactly one intended target? |
| `line1`–`line5` | Will a worker understand the display? |
| `quantity` | Is the value correct and suitable for the device workflow? |
| `nonce` | Does it identify the company, entity, line, and SyncToken? |
| `skipped` | Was any unmapped work deliberately omitted? |

Do not validate only the first command. Multi-line examples are valuable because
they expose mixed device/alias targeting and line-specific values.

### If the rule does not match

The CLI message “the selected rule is disabled or did not match the entity”
usually means one of these:

- the rule name is misspelled;
- `enabled` is false;
- the entity differs from `Invoice`;
- the operation is not listed; or
- a status or custom-field condition did not match.

List the exact rule in YAML and remember that this CLI exercise uses `Manual`
unless you pass `--operation` explicitly.

## Step 5: make one easy customization

In `config/qbo_rules.yaml`, find this line inside the enabled Invoice rule:

```yaml
line2: "{warehouse}:{bin}"
```

Temporarily change it to:

```yaml
line2: "Pick from {warehouse}:{bin}"
```

Run the same map command again. The first command should now contain:

```json
{
  "line2": "Pick from MAIN:A-01-01"
}
```

That is the normal customization loop:

```text
edit YAML or CSV -> run `map` -> inspect JSON -> repeat
```

No Python change or reinstall was needed. Restore the original line after the
experiment, or keep the new wording if it better expresses your intended
sample.

For a real customer, copying the closest rule to a descriptive name is safer
than immediately repurposing every sample. Keep only one overlapping rule
enabled unless multiple outputs are intentional.

## Step 6: start the local service

Start the adapter:

```bash
python server.py
```

The process stays in the foreground and prints request logs. Leave that terminal
open. Stop it later with `Ctrl+C`.

Because both TLS paths are blank, use `http://`, not `https://`, for this local
exercise. Port `8443` does not automatically provide TLS.

If startup reports that a certificate file is missing, reopen `.env` and clear
both `TLS_CERT_FILE` and `TLS_KEY_FILE`. If it reports an authentication setting
is incomplete, make sure both generated local API keys were pasted without
spaces.

## Step 7: inspect health, readiness, and configuration

Open a second terminal in the repository and reactivate the environment:

```bash
source .venv/bin/activate
```

Check whether the process answers:

```bash
curl --fail-with-body http://127.0.0.1:8443/healthz
```

Expected shape:

```json
{
  "status": "ok",
  "time": "2026-07-15T14:30:00.000000+00:00"
}
```

The timestamp will be current UTC. Health proves only that the process can
answer HTTP requests.

Readiness adds sanitized setup information:

```bash
curl --fail-with-body http://127.0.0.1:8443/readyz
```

Look for:

```json
{
  "voodoo_configured": true,
  "connected_qbo_companies": 0,
  "enabled_rules": 1,
  "item_map_rows": 3,
  "worker_enabled": false,
  "dry_run": true
}
```

`voodoo_configured` is true because dry-run mode is safe without a live Voodoo
key. A zero QuickBooks connection count is expected in this guide.

The checked-in template leaves Intuit and webhook credentials blank, so
`qbo_oauth_configured` and `qbo_webhook_configured` should be false in this local
exercise. Later, those readiness flags only check that required strings are
present; they do not contact Intuit or prove a credential works. The connection
count and an intentional sandbox test provide that evidence.

The protected configuration summary shows loaded rules and item-map metadata.
Replace `YOUR_LOCAL_KEY` with `INBOUND_API_KEY`:

```bash
curl --fail-with-body --silent --show-error \
  --header 'X-API-Key: YOUR_LOCAL_KEY' \
  http://127.0.0.1:8443/v1/config
```

You can also visit `http://127.0.0.1:8443/docs` in a browser. FastAPI generates
that interactive API page from the application's route and request models.

## Step 8: preview normalized Voodoo calls over HTTP

The offline mapper printed a normalized action but did not execute it. Now send
the supplied normalized batch through the running adapter:

```bash
curl --fail-with-body --silent --show-error \
  --header 'X-API-Key: YOUR_LOCAL_KEY' \
  --header 'Content-Type: application/json' \
  --data @examples/normalized/device_commands.json \
  http://127.0.0.1:8443/v1/commands
```

This time the service validates the request, claims its event identity in
SQLite, runs the Voodoo client in dry-run mode, and saves the result.

A shortened first response looks like:

```json
{
  "command_count": 2,
  "duplicate": false,
  "event_key": "commands:manual-demo-1047",
  "mode": "direct",
  "results": [
    {
      "index": 0,
      "target": "DEMO-DEVICE-001",
      "response": {
        "dry_run": true,
        "method": "POST",
        "url": "https://www.voodoodevices.com/api/device/DEMO-DEVICE-001/"
      }
    }
  ]
}
```

The real response contains both commands and their complete proposed JSON
bodies. Confirm `dry_run` before treating the result as a safe preview.

### See duplicate protection work

Run the exact same curl command again. The saved top-level result should return
with:

```json
{
  "duplicate": true,
  "event_key": "commands:manual-demo-1047"
}
```

The `event_id` inside the sample file provides the stable identity. Reusing that
identity with different JSON returns HTTP `409 Conflict`; one logical identity
must not describe two different actions.

When creating a genuinely new experiment, change `event_id` to a new stable test
value. Do not add random values to production retries of the same logical job.

## Step 9: inspect the local event history

Read recent event records through the protected API:

```bash
curl --fail-with-body --silent --show-error \
  --header 'X-API-Key: YOUR_LOCAL_KEY' \
  'http://127.0.0.1:8443/v1/events/recent?limit=10'
```

The service has created `var/events.sqlite3`. The event list includes parent and
per-command records. Common statuses are:

| Status | Meaning |
|---|---|
| `succeeded` | The result is saved and an exact retry can replay it. |
| `failed` | The action failed; the error is retained for investigation. |
| `processing` | Work owns a current claim or stopped before completing it. |

The generic event ledger can make an old processing claim retryable after the
configured timeout. The webhook job queue is different: a `qbo_jobs` row left
`processing` by a process crash is not automatically reclaimed. That distinction
matters later when operating real webhooks.

Stop the service in its original terminal with `Ctrl+C`.

At this point you have completed the local path. Nothing lighting up and no
QuickBooks connection are both expected success conditions.

## The two files you will usually change

| File | Change it when... |
|---|---|
| `config/item_locations.csv` | an Item, realm, bin, warehouse, barcode, exact device, Location Alias, or receiving target differs. |
| `config/qbo_rules.yaml` | the triggering entity/operation, conditions, action, display text, color, sound, duration, or unmapped behavior differs. |

You may not need to change Python at all. If a customer needs behavior outside
the existing rules and targets, use the [code tour](CODE_TOUR.md) to locate the
smallest component that owns it.

## Bringing in a real customer entity

When you obtain an entity from a QuickBooks sandbox or customer integration:

1. remove or replace names, addresses, emails, account details, tax data,
   identifiers, free text, and other sensitive values;
2. save the thoroughly sanitized copy under an appropriate `examples/`
   directory or outside the repository;
3. identify which line detail type contains the Item reference and quantity;
4. add CSV rows for one or two test Items;
5. copy the closest rule and keep its operation list narrow;
6. run the offline map command until every result is correct;
7. add a focused test using only synthetic values; and
8. use dry-run HTTP before connecting a real event source.

Do not assume removing a customer name makes a production payload safe. Nested
addresses, references, custom fields, descriptions, and metadata may still
identify the company or its transactions.

## Moving toward a QuickBooks sandbox

The safe next progression is:

1. create an Intuit developer application;
2. set exact sandbox client credentials and redirect URI;
3. keep `QBO_ENVIRONMENT=sandbox`, `DRY_RUN=true`, and trusted TLS verification;
4. expose the adapter through an approved HTTPS endpoint;
5. set `QBO_WORKER_ENABLED=true` only when queued work may be processed;
6. connect one sandbox company;
7. subscribe only to entities used by enabled rules;
8. create one sandbox transaction; and
9. inspect jobs, events, logs, mapping, and dry-run Voodoo requests.

Follow [QuickBooks Setup](QBO_SETUP.md) and [OAuth](OAUTH.md) for the full
connection details.

### API-key authentication and the OAuth connect URL

The default inbound mode requires an API-key header on `/oauth/qbo/connect`.
Typing that URL directly into a browser therefore returns `401` because an
ordinary address-bar request does not include `X-API-Key`.

Fetch the redirect with an authenticated request, without following it:

```bash
curl --include --silent --show-error \
  --header 'X-API-Key: YOUR_INBOUND_KEY' \
  https://your-adapter.example.com/oauth/qbo/connect
```

Copy the complete Intuit URL from the `location:` response header into the
browser. The adapter's OAuth callback is intentionally exempt from inbound
API-key auth; the one-time state value protects that redirect.

The SQLite `oauth_states` table stores that state value in raw form. A successful
callback consumes and deletes it; expiration makes it invalid, and later state
creation cleans expired rows. QuickBooks access and refresh tokens are encrypted
with the Fernet key. Protect the database even though the token columns are
encrypted.

## Moving toward webhooks and CDC

Before enabling the worker, understand three behaviors:

1. A webhook is only a change notice. The worker fetches the current full entity
   before mapping it.
2. Normal worker failures become `retry` until the configured maximum attempts,
   but a process crash can strand a claimed job in `processing`; this starter
   does not automatically reclaim that queue row.
3. CDC processing enqueues ordinary records as `Update` and deleted records as
   `Delete`. It does not recreate the original `Create` operation, so the default
   Create/Manual Invoice rule will not run for a CDC Update.

Use [Webhooks and CDC](WEBHOOKS.md) and the job/event inspection endpoints when
commissioning this layer.

## Moving toward Voodoo callbacks

The callback URL is:

```text
https://your-adapter.example.com/v1/callbacks/voodoo
```

Authentication is supplied in headers. For the default mode:

```text
X-API-Key: <VOODOO_CALLBACK_API_KEY>
```

Do not use `?api_key=`. The callback middleware does not authenticate from query
parameters. GET query parameters are callback data, while POST sends callback
data as JSON.

Start with record-only behavior by leaving `FEEDBACK_URL` blank. Add forwarding
only after the customer has defined the exact business meaning of each callback.

## Where to go next

- [Glossary](GLOSSARY.md) explains backend, QuickBooks, Voodoo, reliability, and
  operations terms in this project's context.
- [Code Tour](CODE_TOUR.md) follows offline mapping, webhooks, OAuth, and callbacks
  through the Python modules.
- [Item Mapping](ITEM_MAPPING.md) documents every CSV column and match priority.
- [Workflow Recipes](WORKFLOWS.md) describes the supplied rule examples.
- [QuickBooks Setup](QBO_SETUP.md) moves the local adapter into an Intuit sandbox.
- [API](API.md) documents the HTTP endpoints.
- [Troubleshooting](TROUBLESHOOTING.md) starts with the symptom you can observe.

You are welcome to copy, rename, simplify, and extend the examples. The intended
workflow is to prove one small path safely, then reuse the same mapping,
validation, authentication, and state mechanics as you broaden the integration.
