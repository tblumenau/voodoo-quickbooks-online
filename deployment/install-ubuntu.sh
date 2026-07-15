#!/usr/bin/env bash
# Install the adapter as a restricted Ubuntu systemd service.
#
# This script performs host-level changes, so read it before running with sudo.
# It deliberately stops after installing files: the operator must replace
# placeholder secrets, review customer mapping/rules, validate in dry-run mode,
# and then start the service. See docs/DEPLOYMENT_UBUNTU.md for that safe sequence.
set -euo pipefail

# Resolve the source repository from this script's location so the command works
# from any current directory. The service unit shipped below is fixed to the
# default /opt path; a different TARGET_DIR also requires adapting that unit.
SOURCE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
TARGET_DIR=${1:-/opt/voodoo-quickbooks-online}
PYTHON_BIN=${PYTHON_BIN:-python3}
SERVICE_USER=voodoo-qbo
STATE_DIR=/var/lib/voodoo-qbo
ENV_FILE=/etc/voodoo-qbo.env
SERVICE_FILE=/etc/systemd/system/voodoo-qbo.service

# Package installation, system-user creation, and /etc/systemd writes require
# root. Failing early is clearer than leaving a half-created deployment.
if [[ ${EUID} -ne 0 ]]; then
  echo "Run this installer as root." >&2
  exit 1
fi

# Install only host prerequisites. Python project packages go into the isolated
# virtual environment below rather than the operating system's Python install.
apt-get update
apt-get install -y python3 python3-venv python3-pip rsync ca-certificates

# The package uses Python 3.11 syntax and declares that minimum in
# pyproject.toml. Some hosts ship an older `python3` by default (for example,
# an unmodified Ubuntu 22.04 installation uses 3.10). Stop with an actionable
# message instead of installing a service that can never start. Operators with
# another maintained interpreter can set PYTHON_BIN=/usr/bin/python3.11 after
# installing that interpreter's venv support.
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python interpreter not found: $PYTHON_BIN" >&2
  exit 1
fi
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "This project requires Python 3.11 or newer; $PYTHON_BIN is $("$PYTHON_BIN" --version 2>&1)." >&2
  echo "Install a supported interpreter plus its venv module, then set PYTHON_BIN to that executable." >&2
  exit 1
fi

# The service account cannot log in interactively. Its home doubles as the one
# writable state directory, keeping application code and secrets separate.
if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$STATE_DIR" --create-home --shell /usr/sbin/nologin "$SERVICE_USER"
fi

# Mirror the reviewed source release. Be aware that --delete also removes target
# files absent from the source, and installed config/ edits are not excluded.
# Keep customer config in a managed external path or back it up before upgrades.
install -d -o root -g root -m 0755 "$TARGET_DIR"
rsync -a --delete \
  --exclude '.env' --exclude '.venv' --exclude 'var/*' --exclude '__pycache__' \
  "$SOURCE_DIR/" "$TARGET_DIR/"

# Recreate/use an application-local environment so runtime dependency versions
# do not alter the host Python. The unit invokes server.py directly, so a console
# entry point is not required for service startup.
"$PYTHON_BIN" -m venv "$TARGET_DIR/.venv"
"$TARGET_DIR/.venv/bin/python" -m pip install --upgrade pip
"$TARGET_DIR/.venv/bin/python" -m pip install -r "$TARGET_DIR/requirements.txt"

# SQLite and the file log must be writable by the service. Mode 0700 prevents
# other unprivileged host users from browsing stored payloads or encrypted tokens.
install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$STATE_DIR"
# Never overwrite an existing environment file during an upgrade. The first-run
# copy still contains placeholders and is intentionally root-readable only.
if [[ ! -f "$ENV_FILE" ]]; then
  cp "$TARGET_DIR/.env.example" "$ENV_FILE"
  sed -i \
    -e "s|^STATE_DB=.*|STATE_DB=$STATE_DIR/events.sqlite3|" \
    -e "s|^LOG_FILE=.*|LOG_FILE=$STATE_DIR/voodoo-qbo.log|" \
    "$ENV_FILE"
  chmod 0600 "$ENV_FILE"
  echo "Created $ENV_FILE. Edit its placeholder credentials before starting the service."
fi

# Install the hardened unit and make systemd notice it. Do not start it here:
# configuration, dry mapping, TLS, and customer workflow review remain manual.
cp "$TARGET_DIR/deployment/voodoo-qbo.service" "$SERVICE_FILE"
systemctl daemon-reload

echo
cat <<MSG
Installed to $TARGET_DIR.

Next steps:
  1. Edit $ENV_FILE.
  2. Replace the sample mapping and review rules under $TARGET_DIR/config/.
  3. Run a dry mapping test as the service user.
  4. Start with: systemctl enable --now voodoo-qbo
MSG
