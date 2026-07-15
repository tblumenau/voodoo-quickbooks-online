# Validation: prove a change without live systems

The repository is designed so most behavior can be checked without an Intuit
account, QuickBooks company, Voodoo device, public server, or customer data. All
automated network-facing tests use fake sessions/clients or dry-run behavior.

That gives you a quick, repeatable loop:

```text
make a small change -> run the focused check -> inspect the result -> repeat
```

A green local suite cannot prove a customer's accounting policy or physical map,
but it can catch syntax, validation, mapping, retry, authentication, and API
contract mistakes before commissioning.

## Prepare the development environment

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
python -m pip install -e .
```

The editable install creates `voodoo-qbo` and uses source changes immediately.
No external service credential is needed for the validation commands below.

## The shortest complete check

Run:

```bash
make check
```

It performs, in order:

1. Ruff lint checks;
2. Ruff formatting check;
3. Python bytecode compilation;
4. JSON Schema/example, YAML, CSV, and JSON validation;
5. local Markdown link validation;
6. generated OpenAPI consistency; and
7. the full pytest suite.

Success ends with passing pytest output and no error from the earlier commands.
If one stage fails, run that individual command from the sections below for a
focused message.

## Run a focused test while editing

Examples:

```bash
pytest -q tests/test_item_map_rules.py
pytest -q tests/test_transactions.py
pytest -q tests/test_webhooks.py
pytest -q tests/test_oauth_qbo_client.py
pytest -q tests/test_worker.py
pytest -q tests/test_app.py
```

Use `-k` to select a named test:

```bash
pytest -q tests/test_transactions.py -k low_stock
```

Focused tests are fast feedback; run the complete check before handing off a
change because modules meet at API and persistence boundaries.

## Lint and format

Check for likely Python mistakes and style issues:

```bash
ruff check .
ruff format --check .
```

Apply safe automatic formatting with:

```bash
ruff format .
```

Some lint fixes can be applied with `ruff check --fix .`, but review the diff and
avoid changing unrelated user work. Ruff configuration lives in `pyproject.toml`.

## Compile Python

```bash
python -m compileall -q server.py voodoo_quickbooks_online scripts tests
```

This catches Python syntax and bytecode-compilation problems. It does not import
the modules, so missing dependencies and circular imports are found by test runs
or explicit import/startup checks instead. No application server starts and no
network request is made.

## Validate examples and schemas

```bash
python scripts/validate_examples.py
```

Expected final line:

```text
Validated 6 schema/example pairs, YAML, CSV, and all JSON files
```

The script:

- checks the JSON Schemas used by its six explicit schema/example pairs are valid;
- validates selected webhook, command, Order, and callback examples against those
  schemas;
- confirms the YAML rule list and CSV identity columns exist; and
- parses every repository JSON file.

Parsing every JSON file catches malformed JSON, but it is not the same as JSON
Schema meta-validation. In particular, `qbo-item-location-map.schema.json` is
currently parsed but has no paired JSON example, so this script does not call
`check_schema()` for it. Add an explicit pair when adding a representative
object-form mapping example.

It does not prove that a sample ID exists in QBO, that a device exists in Voodoo,
or that a customer's workflow is correct.

## Validate Markdown links

```bash
python scripts/check_markdown_links.py
```

Expected output:

```text
Local Markdown links OK
```

This checks that relative file targets exist. It does not contact external URLs
or currently validate heading anchors, so review renamed sections and official
reference links separately.

## Check generated OpenAPI

```bash
python scripts/generate_openapi.py --check
```

The script builds the FastAPI schema with safe generated/test configuration. It
sets dry-run mode, disables the worker, avoids live OAuth/QBO/Voodoo calls, and
uses a temporary SQLite path.

If it says `docs/openapi.json is out of date`, regenerate:

```bash
python scripts/generate_openapi.py
```

Then inspect and commit the generated file with the route/model change. Route
docstrings intentionally appear in OpenAPI, so documentation-only source changes
can require regeneration.

## Run coverage

```bash
make coverage
```

The Makefile enforces an 80% package coverage minimum and prints missed lines.
The documentation uses the same threshold. Coverage is a guardrail, not the
goal: prioritize meaningful success, failure, retry, idempotency, and security
boundary tests over trivial assertions written only to raise a percentage.

For an HTML report during local development:

```bash
pytest --cov=voodoo_quickbooks_online --cov-report=html
```

Open `htmlcov/index.html` locally. The directory is ignored by Git.

## Check shell syntax

```bash
bash -n deployment/install-ubuntu.sh examples/curl/*.sh
```

This parses Bash syntax without running package installation, service changes,
webhook calls, or device commands. It cannot prove deployment permissions,
systemd paths, or external URLs, so also review shell behavior and test installers
on an isolated host.

## Build the package

```bash
python -m build
```

This creates source/wheel artifacts under `dist/` and confirms packaging metadata
can be processed. It does not publish anything. `dist/`, `build/`, and egg-info
directories are ignored.

## Preview mapping directly

Mapping preview is a useful functional validation outside pytest:

```bash
voodoo-qbo --env-file .env map \
  --entity Invoice \
  --rule invoice_created_direct \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

This reads local JSON, YAML, and CSV and prints the normalized action. It does
not start the API or contact external services. Inspect target, display lines,
quantity, nonce, and `skipped` before every rule/map rollout.

## What automated tests cover

- settings parsing and authentication modes;
- QBO OAuth state, callback, token encryption, refresh, and realm handling;
- exact-byte Intuit webhook HMAC validation;
- CloudEvents and legacy webhook normalization;
- durable enqueueing, retries, duplicate handling, and worker outcomes;
- QBO entity reads, bounded HTTP behavior, and CDC requests;
- CSV item/bin/device matching and YAML rule selection;
- transaction-line extraction and all mapping action modes;
- direct device/Location Alias calls and Voodoo Order lifecycle calls;
- callback normalization, persistence, duplicate behavior, and forwarding;
- API auth, health, readiness, mapping, audit, and manual-processing routes;
- schemas/examples/config parsing; and
- generated API contract, links, and syntax in the complete `make check` target.

Packaging is the separate `make build` (or `python -m build`) check described
above; `make check` does not build distribution artifacts.

## Known boundaries the suite does not prove

Automated tests cannot determine:

- whether a customer uses Invoice creation as its real pick release;
- whether QBO subscription/permissions expose the expected fields;
- whether Item IDs and bins are current;
- whether Voodoo tenants, aliases, devices, colors, and sounds are configured;
- whether public DNS, proxy, firewall, TLS renewal, and callbacks work end to end;
- whether a physical acknowledgement should change accounting state;
- whether SQLite volume/retention meets production requirements; or
- whether operator training and rollback procedures are sufficient.

Those checks belong in the staged sandbox/dry-run/test-device commissioning plan.

The suite also documents current behavior rather than hiding limitations. For
example, a process crash can strand a QBO job in `processing`; production-grade
lease recovery needs a specific implementation and crash-focused test.

## When a check fails

1. Read the first failing command and focused message.
2. Re-run that command alone.
3. Change the smallest related file.
4. Re-run the focused test/check.
5. Run `make check` again.

Common corrections:

| Failure | Likely small fix |
|---|---|
| Ruff format | Run `ruff format` on the changed Python file. |
| Compile | Check Python syntax or source encoding near the reported line; use tests/startup checks for dependency or import-cycle problems. |
| Schema/example | Compare the reported field with its JSON Schema. |
| YAML/CSV | Fix indentation, header, required identity, or scalar type. |
| Broken link | Correct the relative path or restore the referenced document. |
| OpenAPI stale | Regenerate after reviewing route/model documentation changes. |
| Focused pytest | Read fixture and assertion; preserve intended boundary behavior. |
| Coverage below 80 | Add meaningful missing-path tests rather than lowering the threshold casually. |

Because every check is local and repeatable, a failed validation is safe feedback:
correct it, rerun it, and keep the integration change small.
