# Helper scripts

These scripts expose small setup and validation tasks without hiding them inside
the running service. Most are safe, offline tools; the CDC helper is the notable
exception because it calls the adapter, which then calls QuickBooks.

Run commands from the repository root with an activated development environment.

## Safety summary

| Script | External call? | Writes? | Purpose |
|---|---:|---:|---|
| `map_qbo_payload.py` | No | No | Delegate to the offline QBO mapper. |
| `generate_fernet_key.py` | No | No | Print a new token-encryption key. |
| `sign_webhook.py` | No | No | Calculate the signature for exact local body bytes. |
| `validate_examples.py` | No | No | Validate schemas/examples and parse config/JSON. |
| `check_markdown_links.py` | No | No | Check relative Markdown file targets. |
| `generate_openapi.py --check` | No | Temporary SQLite is created and removed | Compare generated API schema. |
| `generate_openapi.py` | No | `docs/openapi.json` | Regenerate committed OpenAPI. |
| `reconcile_cdc.py` | Yes, adapter/QBO | May enqueue jobs with `--process` | Request QBO Change Data Capture through the adapter. |

## Offline mapping

```bash
python scripts/map_qbo_payload.py \
  --env-file .env \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

This uses the same CLI mapping code as `voodoo-qbo map`. It reads local entity,
rule, and map files and prints normalized JSON without starting the API or
contacting external services.

## Generate a Fernet key

```bash
python scripts/generate_fernet_key.py
```

Copy the output into `QBO_TOKEN_ENCRYPTION_KEY`. Anyone with the key and token
database can decrypt stored QBO tokens; losing it makes them unreadable. Never
commit, log, or paste a real key into a public issue.

## Sign a webhook body

```bash
python scripts/sign_webhook.py \
  'local-verifier-token' \
  examples/qbo/webhook_cloudevents.json
```

The output is the Base64 HMAC-SHA256 value for the file's exact bytes. If the body
changes after signing—even whitespace or a trailing newline—the signature should
no longer match.

## Validate repository material

```bash
python scripts/validate_examples.py
python scripts/check_markdown_links.py
python scripts/generate_openapi.py --check
```

Use `python scripts/generate_openapi.py` after an intentional route, model, or
route-docstring change. Review the generated diff rather than hand-editing the
large JSON file.

## Request CDC reconciliation

```bash
python scripts/reconcile_cdc.py \
  http://127.0.0.1:8443 \
  123456789012345 \
  2026-07-14T00:00:00Z \
  --api-key 'your-inbound-key'
```

This convenience helper supports the sample default
`INBOUND_AUTH_TYPE=api_key` and always sends `X-API-Key`. For Basic, bearer, or
intentionally disabled inbound auth, adapt its small request-header block or
call the endpoint with a client that supports the selected mode.

Without `--process`, the adapter queries QBO and returns the response without
enqueuing returned records. With `--process`, deleted records become Delete jobs
and other records become Update jobs. That can cause dry-run or live workflow
actions depending on rules, so inspect the time boundary, realm, rules, and
`DRY_RUN` before adding the flag.

CDC does not persist a watermark for you. Record the last successful boundary in
the customer's scheduler/operations system and understand that a Create-only
rule does not match the Update operation assigned to nondeleted CDC records.

## Add another helper

Keep a helper narrow and explicit. Its module docstring and `--help` should say:

- what it reads;
- what it writes;
- which external services it contacts;
- whether it can trigger physical/business effects;
- a safe example command; and
- how failures are reported.

Put reusable business behavior in the package with tests; a script should be a
small, transparent entry point rather than a second hidden implementation.
