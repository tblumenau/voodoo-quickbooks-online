#!/bin/sh
set -eu
BASE_URL=${BASE_URL:-https://localhost:8443}
API_KEY=${API_KEY:?set API_KEY}
curl --fail-with-body --cacert "${CA_FILE:-/etc/ssl/certs/ca-certificates.crt}" \
  -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' \
  --data @examples/normalized/device_commands.json \
  "$BASE_URL/v1/commands"
