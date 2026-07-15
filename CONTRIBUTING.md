# Contributing

Contributions are welcome, including documentation improvements, clearer error
messages, new synthetic examples, mapping recipes, and focused backend changes.
You do not need to understand the whole service before improving one boundary.

The project is an example integration, so clarity is part of correctness. A
future reader should be able to understand why a change exists, how to customize
it, and how to test it safely without access to production systems.

## Set up a development environment

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
python -m pip install -e .
```

The final editable install creates the `voodoo-qbo` command and makes source
changes available without reinstalling after every edit.

Confirm the setup:

```bash
voodoo-qbo --help
pytest -q
```

In a new terminal, reactivate the environment with:

```bash
source .venv/bin/activate
```

## Find the smallest change location

| Desired change | Start here |
|---|---|
| Change a trigger, display line, color, timing, or workflow option | `config/qbo_rules.yaml` |
| Change an item/bin/device assignment | `config/item_locations.csv` |
| Change credentials, URLs, timeouts, dry-run, or auth mode | `.env` / `.env.example` |
| Add request validation or a normalized field | `voodoo_quickbooks_online/models.py` |
| Change QBO transaction-to-Voodoo mapping | `transactions.py` with mapping tests |
| Change CSV resolution | `item_map.py` with item-map tests |
| Change rule selection/conditions | `rules.py` with rule tests |
| Change HTTP routes/orchestration | `app.py` with API tests |
| Change outbound HTTP behavior | `clients.py` or `qbo_client.py` with mocked-client tests |
| Change OAuth/token behavior | `qbo_oauth.py` and `state.py` with OAuth/state tests |
| Change webhook parsing | `qbo_webhooks.py` with synthetic current and legacy payloads |
| Change job retry/processing | `worker.py` and `state.py` with lifecycle/crash tests |
| Improve a learning path | Relevant Markdown plus link/example validation |

Prefer a configuration change when configuration already expresses the business
need. Python changes are welcome when they add a reusable capability or a safer
boundary.

## Repository tour

- `voodoo_quickbooks_online/` contains the service, mapping, clients, OAuth,
  persistence, and worker.
- `config/` contains approachable customer customization surfaces.
- `examples/` contains synthetic requests and expected shapes.
- `quickbooks/schemas/` contains machine-readable JSON Schemas.
- `docs/` teaches setup, concepts, API use, deployment, and troubleshooting.
- `tests/` keeps all network-facing behavior mocked or dry-run.
- `scripts/` provides small validation, preview, signing, CDC, and generation tools.
- `deployment/` contains the Ubuntu installer and systemd example.

Read [Code tour](docs/CODE_TOUR.md) for the complete request journeys.

## Make a focused change

Small changes are easier to review, explain, test, and revert. Keep unrelated
formatting or refactoring out of a behavioral patch. Preserve existing local
changes that are outside your task.

A useful working loop is:

```text
write or update a test
  -> make the smallest change
  -> run the focused test
  -> run offline examples
  -> run the complete check
  -> update novice-facing documentation
```

## Add or adapt a QBO rule

A rule contribution should include:

1. a unique, descriptive name;
2. an explicit entity and business trigger;
3. operations and any status/custom-field conditions;
4. an enabled/disabled default that is safe for existing users;
5. a clear action mode and unmapped-item policy;
6. display/nonce templates that explain the physical result;
7. a synthetic entity fixture or reuse of an appropriate existing example;
8. a mapping test, including ignored/error behavior; and
9. documentation saying when to use the rule and what to customize.

Keep customer-specific identifiers out of shared YAML. If a workflow is too
customer-specific for a general default, document it as a copy-and-adapt recipe.

Test a rule without network calls:

```bash
voodoo-qbo --env-file .env map \
  --entity Invoice \
  --rule your_rule_name \
  --realm SAMPLE_REALM \
  examples/qbo/invoice.json
```

## Test by change type

Run the narrowest relevant test while developing:

```bash
pytest -q tests/test_item_map_rules.py
pytest -q tests/test_transactions.py
pytest -q tests/test_webhooks.py
pytest -q tests/test_oauth_qbo_client.py
pytest -q tests/test_worker.py
pytest -q tests/test_app.py
```

Then run the full repository check:

```bash
make check
make coverage
```

`make check` covers lint, formatting, compilation, examples, local Markdown
links, generated OpenAPI consistency, and tests. `make coverage` enforces the
project's configured 80% minimum; meaningful boundary and failure tests matter
more than increasing a number with trivial assertions.

See [Validation](docs/VALIDATION.md) for individual commands and expected scope.

## Keep tests offline and deterministic

Automated tests must not contact Intuit, QuickBooks, Voodoo, customer middleware,
or production infrastructure. Use injected fake clients/sessions, temporary
SQLite files, synthetic fixtures, and dry-run behavior.

Cover both the success path and the safety boundary. Useful examples include:

- missing/ambiguous targets;
- disabled or nonmatching rules;
- duplicate keys with same and different payloads;
- OAuth state expiry and refresh-token rotation;
- webhook signature mismatch and both payload formats;
- QBO rate limits/401 refresh behavior;
- partial command failure and replay;
- worker retry/terminal failure; and
- callback forwarding failure and duplicate replay.

If you fix the current stranded-`processing` job limitation, include a test that
simulates a crash/lease expiry and proves recovery cannot duplicate uncertain
remote effects silently.

## Write documentation for the novice reader

Documentation and code comments should assume the reader knows basic programming
but may be new to HTTP services, OAuth, webhooks, queues, SQLite, TLS, and
systemd.

Good documentation:

- starts with what the reader will accomplish;
- defines jargon before relying on it;
- says whether a command contacts a service, writes state, or causes a physical effect;
- gives copyable commands and a small expected-result fragment;
- explains the likely correction when a step fails;
- points to the exact small file/setting to customize;
- uses encouraging, concrete language rather than vague claims; and
- states sample limitations honestly.

For source documentation:

- give every module a business-role docstring;
- document classes and non-obvious functions by purpose and observable behavior;
- use route docstrings to improve generated OpenAPI;
- explain **why** safety, retry, and idempotency branches exist;
- name easy configuration extension points; and
- avoid comments that merely restate Python syntax.

Run local link validation after Markdown edits:

```bash
python scripts/check_markdown_links.py
```

If route docstrings/models change, regenerate and commit OpenAPI:

```bash
python scripts/generate_openapi.py
```

## Handle sample data safely

Every committed example must be synthetic, copied from public official
documentation when licensing permits, or captured from a sandbox and completely
sanitized. State its origin in the relevant documentation.

Remove or replace:

- names and company/customer/vendor identity;
- QBO realm and transaction IDs;
- addresses, email, phone, price, and account information;
- item IDs, SKUs, barcodes, and catalog descriptions that identify a customer;
- device IDs, locations, bins, hostnames, callback URLs, and nonces;
- tokens, signatures, secrets, database contents, and private certificates; and
- timestamps or opaque values that could correlate to a real incident.

“Test data” is not automatically safe. Review the final file as if it were public.

## Code and error-message style

- Keep Python compatible with the version declared in `pyproject.toml`.
- Let Ruff format imports and code; do not hand-format around it.
- Preserve type hints at public boundaries.
- Raise the focused project exception for mapping, OAuth, webhook, or remote
  service failures where appropriate.
- Make an error name the invalid concept and the smallest correction when safe.
- Never include configured secret values in an error or log.
- Keep outbound side effects behind clients so tests can inject fakes.
- Keep mapping transformations inspectable without network calls.

## Before submitting a change

Confirm:

- [ ] the change has one clear purpose;
- [ ] behavior changes have focused success and failure tests;
- [ ] no automated test needs an external service;
- [ ] fixtures and logs are synthetic and sanitized;
- [ ] configuration defaults remain safe for existing users;
- [ ] novice-facing docs and inline comments explain new behavior;
- [ ] local Markdown links and generated OpenAPI are current;
- [ ] `make check` passes;
- [ ] `make coverage` passes; and
- [ ] the description notes limitations, operational effects, and any manual
      deployment step.

An integration example becomes adaptable when readers can see and verify each
small decision. Clear tests and documentation are therefore first-class parts of
every contribution.
