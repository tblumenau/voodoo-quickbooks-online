#!/bin/sh
set -eu
BASE_URL=${BASE_URL:-https://localhost:8443}
TOKEN=${QBO_WEBHOOK_VERIFIER_TOKEN:?set QBO_WEBHOOK_VERIFIER_TOKEN}
PAYLOAD=examples/qbo/webhook_cloudevents.json
SIGNATURE=$(python scripts/sign_webhook.py "$TOKEN" "$PAYLOAD")
curl --fail-with-body --cacert "${CA_FILE:-/etc/ssl/certs/ca-certificates.crt}" \
  -H "intuit-signature: $SIGNATURE" -H 'Content-Type: application/json' \
  --data-binary "@$PAYLOAD" "$BASE_URL/v1/qbo/webhooks"
