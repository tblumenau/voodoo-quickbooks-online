# Security policy

Thank you for reporting security concerns responsibly. This adapter can handle
accounting data, OAuth tokens, warehouse locations, and device-control requests,
so a private report gives maintainers time to understand and correct a problem
without exposing customers.

## Report a vulnerability privately

Use GitHub private vulnerability reporting from the repository's **Security**
tab when it is enabled. Otherwise contact the repository owner through an
established confidential company channel and ask for the security-reporting
contact before sending technical details.

Do **not** open a public issue containing:

- credentials, API keys, client secrets, verifier tokens, or OAuth tokens;
- the QBO token-encryption key or SQLite database;
- customer/company names, realm IDs, transaction contents, prices, or addresses;
- production item maps, warehouse locations, device IDs, or private URLs;
- logs containing customer payloads;
- a working exploit against a reachable deployment; or
- any other data that would increase risk if indexed publicly.

If no private channel can be located, open a minimal public issue stating only
that you need a private security contact. Do not include reproduction details or
sensitive evidence in that issue.

## What makes a useful report

Provide the smallest sanitized description that lets a maintainer reproduce and
assess the issue:

- affected version/commit and deployment pattern;
- affected route, module, or configuration boundary;
- prerequisites and step-by-step reproduction using synthetic values;
- expected versus observed behavior;
- likely confidentiality, integrity, availability, or physical-effect impact;
- whether you believe the issue is already being exploited; and
- a suggested correction, if you have one.

Never send live secrets to prove impact. Replace them with obvious placeholders,
redact realm/device/customer identity, and prefer a synthetic payload.

Maintainers should acknowledge privately, establish a safe communication path,
assess scope, coordinate a fix and disclosure plan, and avoid promising a public
timeline before impact is understood. This example repository does not publish a
formal response-time or supported-version guarantee; deploy the current reviewed
release and apply security updates promptly.

## Security model in brief

The adapter separates these trust boundaries:

- administrative API access;
- Voodoo callback access;
- default-on Intuit webhook signature verification;
- Intuit OAuth client authentication and encrypted QBO token storage;
- outbound Voodoo API access; and
- optional customer feedback forwarding.

Use a different credential for each boundary. A compromise of one connection
should not automatically authorize every other connection.

## Minimum production expectations

Production deployments should use:

- trusted TLS for inbound and outbound network traffic;
- an administrative authentication mode other than `none`;
- a separate callback credential;
- `QBO_WEBHOOK_REQUIRE_SIGNATURE=true`;
- a stable, protected `QBO_TOKEN_ENCRYPTION_KEY`;
- an explicit `QBO_ALLOWED_REALMS` list;
- an unprivileged service account and restrictive environment/database permissions;
- `LOG_PAYLOADS=false`;
- tested backup, restoration, retention, monitoring, and credential rotation; and
- sandbox/dry-run/test-device commissioning before live rollout.

Keep TLS verification enabled. Resolve certificate and trust problems instead of
setting `QBO_VERIFY_TLS`, `VOODOO_VERIFY_TLS`, or `FEEDBACK_VERIFY_TLS` to false.

## Important sample limitations

This is adaptable reference code, not a complete security platform. In
particular:

- static API-key/Basic/bearer modes do not provide per-user roles or identity;
- health, readiness, and generated API documentation need edge-level access
  controls if they should not be public;
- request-size checking is not a full rate-limit or denial-of-service defense;
- SQLite is intended for a single-host sample deployment;
- QBO jobs stranded as `processing` after a crash are not automatically reclaimed;
- multi-step Voodoo Order actions can require manual reconciliation after a
  partial/uncertain failure;
- event and job history has no automatic retention policy; and
- the built-in file logger does not rotate itself.

These boundaries are documented so an implementation team can add the controls
its environment requires without mistaking the sample for a finished platform.

## Protect local and example data

The committed payloads and identifiers are synthetic. Replace every placeholder
secret and target. Never commit `.env`, private keys, SQLite state, logs,
production map exports, or captured unsanitized QBO/Voodoo messages.

Before sharing a test fixture, remove or replace names, realm IDs, transaction
IDs, addresses, item identifiers, SKUs, prices, device IDs, barcodes, URLs,
timestamps that identify an incident, and opaque tokens.

For the full operational checklist, threat boundaries, backup guidance, and
incident-response outline, read
[Security and operations](docs/SECURITY_AND_OPERATIONS.md).
