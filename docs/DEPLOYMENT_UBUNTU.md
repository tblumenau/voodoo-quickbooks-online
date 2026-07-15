# Deploy on Ubuntu with systemd

This guide turns the local Python example into a long-running Ubuntu service.
The supplied installer handles the repetitive operating-system work; you still
choose the public URL, TLS arrangement, credentials, QuickBooks company, item
map, and workflow rules.

If Linux services, file ownership, or reverse proxies are new to you, that is
fine. Work through the stages in order and keep `DRY_RUN=true` until the service
has passed its configuration and mapping checks.

## What the deployment contains

The default installation uses:

| Path or name | Purpose |
|---|---|
| `/opt/voodoo-quickbooks-online` | Read-only application copy and Python virtual environment. |
| `/etc/voodoo-qbo.env` | Root-readable service configuration and secrets. |
| `/var/lib/voodoo-qbo` | Writable SQLite state and application log directory. |
| `voodoo-qbo` | Unprivileged Linux service account with no interactive shell. |
| `/etc/systemd/system/voodoo-qbo.service` | Unit telling systemd how to run and restrict the process. |

The installer does not start the service. That pause is intentional: the copied
environment file still contains placeholders, and a novice has time to review
every customer-specific value before anything can call an external service.

## Before installing

Prepare:

- an Ubuntu or Debian-family host with Python 3.11 or newer available;
- root or `sudo` access;
- DNS for the public callback/webhook hostname;
- inbound HTTPS reachability from Intuit and Voodoo where those features are used;
- outbound HTTPS reachability to Intuit, QuickBooks, Voodoo, and optional feedback;
- a TLS plan: reverse proxy or direct Uvicorn certificate files;
- customer-approved secrets and a QuickBooks sandbox for commissioning; and
- a secure backup location for the SQLite database and encryption key.

Check the host:

```bash
python3 --version
uname -a
```

The installer checks the interpreter before copying the application. Some
releases, including a default Ubuntu 22.04 installation, provide Python 3.10 as
`python3`; that is too old for this project. Install a maintained Python 3.11+
interpreter and its `venv` support first. If the supported executable is not
named `python3`, select it explicitly when installing:

```bash
sudo env PYTHON_BIN=/usr/bin/python3.11 deployment/install-ubuntu.sh
```

Use the real path reported by `command -v python3.11`. The installer creates the
service virtual environment with that interpreter and exits with a clear version
message if it is older than 3.11.

Run deployment from a reviewed, trusted copy of the repository. The installer
runs package-manager and systemd commands as root, so read it before execution:

```bash
less deployment/install-ubuntu.sh
less deployment/voodoo-qbo.service
```

## Choose how HTTPS reaches the adapter

Intuit webhook delivery requires a publicly trusted HTTPS endpoint. Two common
arrangements are:

### Option A: reverse proxy terminates TLS

```text
Internet -> Caddy/nginx/Apache on HTTPS -> adapter on private HTTP port 8443
```

This is often easiest for certificate renewal and private-key permissions. In
`/etc/voodoo-qbo.env`, leave:

```env
TLS_CERT_FILE=
TLS_KEY_FILE=
```

Bind the adapter to a private interface and configure the proxy to preserve the
request body used for Intuit signature verification. Apply request-size and
timeout policies deliberately at both layers.

When the proxy runs on the same host, the template's `SERVER_HOST=127.0.0.1` is
usually the right private binding. If the proxy runs elsewhere, bind to a
specific protected interface and permit traffic only from that proxy.

### Option B: Uvicorn terminates TLS directly

```text
Internet -> adapter HTTPS port 8443
```

The local-safe template binds only to `127.0.0.1`, which the Internet cannot
reach. For direct TLS, set `SERVER_HOST` to the host's intended externally
reachable interface address, or to `0.0.0.0` only when listening on every IPv4
interface is deliberate. Then set both certificate paths:

```env
SERVER_HOST=0.0.0.0
TLS_CERT_FILE=/path/to/fullchain.pem
TLS_KEY_FILE=/path/to/privkey.pem
```

The `voodoo-qbo` service user must be able to read them without making the
private key world-readable. Restrict inbound port `8443` with the host/cloud
firewall to the sources the design requires, and do not expose administrative
routes broadly just because webhook/callback routes must be public. Restart the
service after certificate renewal.

Whichever option you choose, `QBO_REDIRECT_URI`, the Intuit-registered redirect,
and the real public URL must match exactly.

## Run the installer

From the repository root:

```bash
sudo deployment/install-ubuntu.sh
```

The script:

1. installs Python, virtual-environment, rsync, and certificate packages;
2. verifies that the selected `PYTHON_BIN` is Python 3.11 or newer;
3. creates the locked-down `voodoo-qbo` user if needed;
4. copies the project to `/opt/voodoo-quickbooks-online`;
5. creates a virtual environment and installs runtime dependencies;
6. creates `/var/lib/voodoo-qbo` with private ownership;
7. creates `/etc/voodoo-qbo.env` only if it does not already exist;
8. installs the systemd unit; and
9. reloads systemd metadata without enabling or starting the service.

### Important fixed-path limitation

`install-ubuntu.sh` accepts a target-directory argument, but the supplied
`voodoo-qbo.service` currently hardcodes `/opt/voodoo-quickbooks-online` in both
`WorkingDirectory` and `ExecStart`. Use the default path unless you also edit and
review the unit to match the custom target. Passing another directory by itself
creates an installation the default service cannot start.

This limitation is small to remove: template the target into a generated unit or
use a systemd environment/specifier design, then test installation and upgrade
paths. Until that change exists, the default command above is the safe path.

## Configure the service

Open the environment file as root:

```bash
sudoedit /etc/voodoo-qbo.env
```

At minimum, review:

- listener and TLS values;
- `INBOUND_*` administrative authentication;
- `CALLBACK_*` callback authentication;
- `VOODOO_API_KEY` and `DRY_RUN`;
- paths to rules, item map, state database, and log;
- Intuit/QBO environment, application values, verifier token, and encryption key;
- allowed realm IDs;
- worker timing; and
- optional feedback forwarding.

The installer changes these persistent paths for you:

```env
STATE_DB=/var/lib/voodoo-qbo/events.sqlite3
LOG_FILE=/var/lib/voodoo-qbo/voodoo-qbo.log
```

Keep this during commissioning:

```env
QBO_ENVIRONMENT=sandbox
DRY_RUN=true
LOG_PAYLOADS=false
```

Generate the Fernet key on a trusted machine or host:

```bash
/opt/voodoo-quickbooks-online/.venv/bin/python \
  /opt/voodoo-quickbooks-online/scripts/generate_fernet_key.py
```

Copy its complete output into `QBO_TOKEN_ENCRYPTION_KEY`, then remove it from
terminal scrollback or temporary notes according to your secret-handling policy.

## Put customer mapping and rules in place

The installed examples are:

```text
/opt/voodoo-quickbooks-online/config/item_locations.csv
/opt/voodoo-quickbooks-online/config/qbo_rules.yaml
```

You may edit those copies for an initial deployment, but read the upgrade warning
below: a later installer run uses `rsync --delete` and can overwrite in-tree
customizations.

A cleaner production arrangement is to keep reviewed customer configuration in
a separately managed, read-only directory and point to it:

```env
QBO_RULES_FILE=/etc/voodoo-qbo/qbo_rules.yaml
QBO_ITEM_MAP_FILE=/etc/voodoo-qbo/item_locations.csv
```

Create that directory and files with root ownership and only the read permission
the service needs. The included unit's `ProtectSystem=strict` still permits reads
from system paths; only writes are restricted to its declared writable path.

## Run a dry mapping check before systemd

The deployment virtual environment installs runtime dependencies, but the
installer does not install the project's `voodoo-qbo` console entry point. Run
the bundled wrapper from the installed working directory:

```bash
cd /opt/voodoo-quickbooks-online
sudo .venv/bin/python scripts/map_qbo_payload.py \
  --env-file /etc/voodoo-qbo.env \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

This command reads the protected environment file as root, performs a pure
mapping preview, and does not contact QBO or Voodoo. Inspect every target,
display line, quantity, and skipped line.

If your customer files are readable by the service user without exposing the
secret environment file, you can create a separate sanitized preview environment
for non-root testing. Avoid changing `/etc/voodoo-qbo.env` to world-readable.

## Start and inspect the service

Enable it at boot and start it now:

```bash
sudo systemctl enable --now voodoo-qbo
sudo systemctl status voodoo-qbo
```

Follow logs:

```bash
sudo journalctl -u voodoo-qbo -f
```

In another terminal, test the local listener:

```bash
curl --include http://127.0.0.1:8443/healthz
curl --include http://127.0.0.1:8443/readyz
```

Use `https` when the adapter itself terminates TLS. A healthy process returns
`200` from `/healthz`; readiness may return `503` with useful false fields until
configuration is complete.

Then authenticate a sanitized configuration read:

```bash
curl \
  --header 'X-API-Key: replace-with-the-inbound-key' \
  http://127.0.0.1:8443/v1/config
```

## Commission in small stages

Use this ladder rather than switching everything on at once:

1. **Offline synthetic mapping:** no service or network calls.
2. **Local service with `DRY_RUN=true`:** validate HTTP, auth, state, and outbound
   request shapes without contacting Voodoo.
3. **QuickBooks sandbox:** complete OAuth and fetch real sandbox entities.
4. **Signed webhook intake:** confirm queueing and worker results in dry run.
5. **One test Voodoo device:** set `DRY_RUN=false` only for a controlled target.
6. **Small pilot:** enable one rule and a limited item map.
7. **Production expansion:** add rules/items after reviewing pilot evidence.

Returning to `DRY_RUN=true`, disabling a YAML rule, or setting `enabled=false` on
a CSV row are quick rollback tools while investigating mappings.

## Understand the systemd protections

The unit runs as `voodoo-qbo`, not root, and applies several restrictions:

| Setting | Plain-language purpose |
|---|---|
| `NoNewPrivileges=true` | Process and children cannot gain additional privilege. |
| `PrivateTmp=true` | Gives the service an isolated temporary directory. |
| `ProtectHome=true` | Hides home directories from the service. |
| `ProtectSystem=strict` | Makes most of the filesystem read-only. |
| `ReadWritePaths=/var/lib/voodoo-qbo` | Allows state/log writes only in the intended directory. |
| `UMask=0077` | New files are private by default. |
| kernel/control-group restrictions | Prevent this application from modifying host-level runtime controls. |

These safeguards are valuable, but they also explain common permission errors.
If you move `STATE_DB` or `LOG_FILE`, update `ReadWritePaths` to a narrow matching
directory. Do not disable all hardening to solve one path problem.

## Logs and monitoring

The application writes to `LOG_FILE` and systemd also captures console output in
the journal. Monitor at least:

- service restart/failure state;
- `/healthz` and `/readyz`;
- recent QBO jobs in retry/failed/processing;
- recent outbound/callback failures;
- OAuth token expiry/reconnection needs;
- certificate expiry;
- SQLite/log disk growth; and
- webhook traffic unexpectedly discarded by realm allowlisting.

The application file logger does not rotate itself. Configure `logrotate`, use a
journald-only policy, or send logs to an approved platform. Keep
`LOG_PAYLOADS=false` in production unless a short, controlled investigation
requires otherwise.

## Back up and restore state

The important pair is:

```text
/var/lib/voodoo-qbo/events.sqlite3
QBO_TOKEN_ENCRYPTION_KEY from /etc/voodoo-qbo.env
```

The database contains encrypted QBO tokens, OAuth state, webhook jobs, event
payloads, results, and errors. The key decrypts stored tokens. Protect both, and
store them together as one recovery set without putting them in the same broadly
accessible archive.

SQLite WAL mode can create `events.sqlite3-wal` and `events.sqlite3-shm` while
the process runs. Use SQLite's online backup facility or stop the service before
copying files:

```bash
sudo systemctl stop voodoo-qbo
# Perform the approved protected copy here.
sudo systemctl start voodoo-qbo
```

Test restoration on an isolated host. Confirm file ownership, environment paths,
encryption key, QBO environment, and dry-run mode before allowing outbound work.

## Upgrade without losing customer configuration

The installer copies source with `rsync --delete`. It excludes `.env`, `.venv`,
and `var`, but it does **not** exclude `config/qbo_rules.yaml` or
`config/item_locations.csv`. Rerunning it can overwrite edits made directly under
the installed `config/` directory and delete other untracked files in the target.

Before an upgrade:

1. Back up state, environment, rules, and the item map.
2. Stop the service **before** any application files or virtual-environment files
   are replaced:

   ```bash
   sudo systemctl stop voodoo-qbo
   ```

3. While the service is stopped, edit `/etc/voodoo-qbo.env` and set
   `DRY_RUN=true`. This setting survives the installer because the installer does
   not replace an existing environment file.
4. Compare the new example configuration with customer configuration. Keep
   customer rules/map outside the application tree, or copy the reviewed customer
   versions into the source tree used for installation.
5. Run the installer from the reviewed release. The installer replaces code and
   updates `.venv`, but it deliberately does not start the service.
6. Rerun offline validation and a mapping preview while `DRY_RUN=true`.
7. Start the service and inspect health, readiness, and logs:

   ```bash
   sudo systemctl start voodoo-qbo
   ```

8. Complete the same sandbox/test-device commissioning checks. Change
   `DRY_RUN=false` and restart only after those checks pass.

The stop-to-start interval above is the expected service interruption. A
production team that needs near-zero downtime should build and validate a
separate release directory, virtual environment, and rollback procedure rather
than modifying the active environment in place.

## Roll back

A simple code rollback is:

1. set `DRY_RUN=true` or stop the service if physical effects are uncertain;
2. restore the previous reviewed application release and customer configuration;
3. preserve the current database unless schema/release notes require a tested
   database restore;
4. reinstall runtime dependencies for that release;
5. restart and inspect logs/readiness; and
6. run a sandbox or test-device check.

Do not blindly restore an older SQLite file over newer event history; decide
whether token and queue state also need to move back. This sample has no database
migration framework, so treat future schema-changing releases as explicit
deployment work.

## Certificate renewal

If Uvicorn reads the certificate files directly, restart after renewal:

```bash
sudo systemctl restart voodoo-qbo
```

If a reverse proxy terminates TLS, reload that proxy instead. In either case,
test the public OAuth callback, webhook path, and certificate chain—not only the
local health endpoint.

## Useful service commands

```bash
sudo systemctl start voodoo-qbo
sudo systemctl stop voodoo-qbo
sudo systemctl restart voodoo-qbo
sudo systemctl status voodoo-qbo
sudo systemctl disable --now voodoo-qbo
sudo journalctl -u voodoo-qbo -n 200 --no-pager
```

Stopping the service does not delete state or revoke QuickBooks consent. Disabling
it prevents automatic start at boot.

## Where to adapt deployment

| Goal | Focused change |
|---|---|
| Use a different install directory | Template/edit both systemd paths and test installer upgrades. |
| Use external customer config | Set `QBO_RULES_FILE` and `QBO_ITEM_MAP_FILE` to protected read-only paths. |
| Put state elsewhere | Change `STATE_DB`, `LOG_FILE`, ownership, backups, and the unit's `ReadWritePaths`. |
| Use a reverse proxy | Leave TLS paths blank, bind privately, preserve webhook bodies, and configure trusted HTTPS. |
| Run several web/worker processes | Replace in-process locks/worker and SQLite queue with shared coordination first. |
| Use containers/cloud services | Preserve the same secret, persistence, TLS, idempotency, and commissioning boundaries. |

The service is deliberately conventional Python plus systemd. Once one default
deployment works, each of these changes is localized and can be tested without
changing the QBO-to-Voodoo mapping logic.
