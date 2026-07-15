# Deployment files

This directory contains one conventional Ubuntu/systemd deployment example. You
do not need it for the local dry run. Use it after mapping, rules, and the local
API make sense.

## Files

### `install-ubuntu.sh`

The root-run installer:

- installs Python, virtual-environment, rsync, and CA-certificate packages;
- verifies that `PYTHON_BIN` (default `python3`) is Python 3.11 or newer;
- creates the unprivileged `voodoo-qbo` service account;
- copies the repository under `/opt/voodoo-quickbooks-online`;
- creates a runtime virtual environment and installs dependencies;
- creates private state/log storage under `/var/lib/voodoo-qbo`;
- creates `/etc/voodoo-qbo.env` only when it does not already exist;
- installs the systemd unit; and
- reloads systemd without starting the service.

Review it before running because it uses `apt-get`, creates a system user, and
writes under `/opt`, `/etc`, and `/var/lib`.

### `voodoo-qbo.service`

The unit runs `server.py` as the restricted `voodoo-qbo` user, restarts on
failure, loads `/etc/voodoo-qbo.env`, and applies filesystem/kernel hardening.
Its application paths are fixed to `/opt/voodoo-quickbooks-online`, and its only
declared writable application path is `/var/lib/voodoo-qbo`.

## Important limitations before rerunning

- Although the installer accepts a target argument, the included unit hardcodes
  `/opt/voodoo-quickbooks-online`. Use the default unless you also adapt/test the
  unit.
- Source copying uses `rsync --delete`. It preserves the environment file and
  runtime `var`, but it can overwrite edits made directly to installed
  `config/qbo_rules.yaml` and `config/item_locations.csv` and delete other files
  absent from the source tree.
- The installer does not start the service because secrets and customer mapping
  still need review.
- The runtime install does not create the `voodoo-qbo` console script; the
  systemd unit deliberately launches `server.py` with the virtual-environment
  Python.

Back up environment, state, rules, and item map before upgrades. Consider storing
customer rules/map in a separately managed read-only path and pointing
`QBO_RULES_FILE` and `QBO_ITEM_MAP_FILE` there.

## Default installation

This command assumes `python3 --version` reports 3.11 or newer:

```bash
sudo deployment/install-ubuntu.sh
sudoedit /etc/voodoo-qbo.env
sudo systemctl enable --now voodoo-qbo
sudo systemctl status voodoo-qbo
```

If the supported interpreter has another name, install its `venv` support and
select it explicitly, for example
`sudo env PYTHON_BIN=/usr/bin/python3.11 deployment/install-ubuntu.sh`. The full
guide explains the version check before any application files are copied.

Do not start until every placeholder credential is replaced or an optional
feature is deliberately left blank, `DRY_RUN=true`, and the mapping preview is
correct.

The complete staged procedure, TLS choices, smoke tests, hardening explanations,
backups, upgrades, and rollback are in
[Deploy on Ubuntu with systemd](../docs/DEPLOYMENT_UBUNTU.md).
