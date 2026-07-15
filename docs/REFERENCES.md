# Official references and when to use them

This project explains the specific sample implementation. Vendor documentation
remains authoritative for supported fields, endpoints, limits, subscription
behavior, and current platform requirements.

You do not need to read every link before the first dry run. Start with the
project's [getting-started guide](GETTING_STARTED.md), then use the section that
matches the part you are adapting.

External documentation can change. Record the vendor page and access date when a
customer decision depends on a specific contract, and recheck it before a
production rollout or vendor-version upgrade.

## Intuit and QuickBooks Online

### Start an integration or OAuth connection

- [Intuit authentication and authorization overview](https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization) — begin here to understand the user-consent requirement and available OAuth guidance.
- [Set up OAuth 2.0](https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization/oauth-2.0) — use for current client, scope, redirect URI, authorization-code, access-token, refresh-token, and realm-ID behavior.
- [OAuth scopes](https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization/scopes) — confirm the permission category the Intuit app requests.
- [OAuth FAQ](https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization/faq) — consult for token lifetime, reconnect, and common conceptual questions.
- [OAuth/OpenID discovery documents](https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization/oauth-openid-discovery-doc) — source for current Intuit endpoint metadata when replacing hard-coded OAuth URLs.
- [OAuth error troubleshooting](https://developer.intuit.com/app/developer/qbo/docs/develop/troubleshooting/oauth-errors) — use when the company selector, redirect, scope, token exchange, or reconnect flow fails.

This adapter implements the authorization-code flow directly with `requests`;
it does not require an Intuit language SDK.

### Configure and operate webhooks

- [Webhooks overview](https://developer.intuit.com/app/developer/qbo/docs/develop/webhooks) — explains the role of QBO change notifications.
- [Configure webhooks](https://developer.intuit.com/app/developer/qbo/docs/develop/webhooks/configure-webhooks) — use while setting the endpoint, selecting supported entities/operations, and copying the verifier token.
- [Webhook best practices](https://developer.intuit.com/app/developer/qbo/docs/develop/webhooks/best-practices) — authoritative guidance for prompt acknowledgement, asynchronous processing, concurrency, ordering, retry, and CDC reconciliation.

The project's [webhook guide](WEBHOOKS.md) explains how those concepts map to
the included signature check, SQLite queue, worker, and current limitations.

### Read QBO entities and reconcile changes

- [QuickBooks Online development hub](https://developer.intuit.com/app/developer/qbo/docs/develop) — navigate current Accounting API concepts, workflows, API Explorer, sandbox, and troubleshooting material.
- [REST API features](https://developer.intuit.com/app/developer/qbo/docs/learn/rest-api-features) — request headers, base URLs, representations, and general API behavior.
- [Change Data Capture](https://developer.intuit.com/app/developer/qbo/docs/develop/explore-the-quickbooks-online-api/change-data-capture) — supported CDC behavior and time-window requirements.
- [Data queries](https://developer.intuit.com/app/developer/qbo/docs/develop/explore-the-quickbooks-online-api/data-queries) — QBO query-language rules for anyone extending `QBOClient.query()`.
- [Minor versions](https://developer.intuit.com/app/developer/qbo/docs/learn/explore-the-quickbooks-online-api/minor-versions) — check before changing `QBO_MINOR_VERSION` or relying on a versioned field.
- [Account entity reference](https://developer.intuit.com/app/developer/qbo/docs/api/accounting/all-entities/account) — a specific entity-reference example; use the API Explorer/development hub to select Invoice, SalesReceipt, Estimate, PurchaseOrder, Item, or another entity rather than treating this Account page as an all-entities index.
- [QuickBooks Online release notes](https://developer.intuit.com/app/developer/qbo/docs/release-notes/general-release-notes) — review for platform and documentation changes before upgrades.

### Understand QuickBooks inventory scope

- [QuickBooks inventory product help](https://quickbooks.intuit.com/learn-support/en-us/help-article/inventory-management/add-inventory-products-quickbooks-online/L4FZfO0G6_US_en_US) — product-level overview of inventory items and subscription availability.

QuickBooks product help and the Accounting API reference answer different
questions. Use product help for what an administrator sees and API docs for the
JSON/HTTP contract.

## Voodoo Robotics

### Send device commands

- [Voodoo developer portal](https://developer.voodoorobotics.com/) — current navigation for getting started, system concepts, authentication, REST APIs, and support topics.
- [REST API overview](https://developer.voodoorobotics.com/api/rest-api) — base URLs and device, multi-device/Location Alias, Order, sequence, and related endpoints.
- [Authentication](https://developer.voodoorobotics.com/api/authentication) — confirm the Voodoo server's supported authentication choices and header format.
- [Device OpenAPI document](https://bblock-demo.voodoorobotics.com/devices/openapi.json) — machine-readable device API contract useful for request-field and endpoint verification.

### Use Voodoo Orders and feedback

- [Orders API](https://developer.voodoorobotics.com/api/orders) — current Order, shipment, item, launch, abort, and delete behavior.
- [Closed-loop callbacks](https://developer.voodoorobotics.com/docs/closed-loop) — callback configuration, device acknowledgement fields, Order business events, and nonce behavior.
- [Machine-readable/full documentation](https://voodoorobotics.com/llms-full.txt) — consolidated text reference; verify critical behavior against the focused page or OpenAPI contract as well.

Voodoo Orders are optional. The direct-device path in this sample is a complete
first integration and is usually the easiest place to start.

## Python and backend building blocks

These references are useful when changing the reusable service machinery rather
than only YAML, CSV, or environment settings.

### Web service and validation

- [FastAPI first steps](https://fastapi.tiangolo.com/tutorial/first-steps/) — explains routes, automatic OpenAPI, and interactive docs.
- [FastAPI metadata and docs URLs](https://fastapi.tiangolo.com/tutorial/metadata/) — use when customizing `/docs`, `/openapi.json`, tags, title, or descriptions.
- [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/) — field validation, aliases, model configuration, and serialization used in `models.py`.
- [Uvicorn settings](https://www.uvicorn.org/settings/) — listener, workers, logging, and TLS options behind `server.py`.

### HTTP, retry, and configuration

- [Requests user guide](https://requests.readthedocs.io/en/latest/user/quickstart/) — Python HTTP sessions, requests, responses, errors, and timeouts.
- [urllib3 Retry reference](https://urllib3.readthedocs.io/en/stable/reference/urllib3.util.html#urllib3.util.Retry) — retry counters, backoff, allowed methods, status lists, and `Retry-After` behavior used by the clients.
- [python-dotenv documentation](https://saurabh-kumar.com/python-dotenv/) — `.env` loading and process-environment precedence.
- [PyYAML documentation](https://pyyaml.org/wiki/PyYAMLDocumentation) — YAML loading and scalar behavior relevant to rule files.

### Persistence and encryption

- [Python `sqlite3` documentation](https://docs.python.org/3/library/sqlite3.html) — connections, transactions, row handling, and SQL APIs used by `state.py`.
- [SQLite WAL documentation](https://www.sqlite.org/wal.html) — write-ahead logging, sidecar files, concurrency, and checkpoint considerations.
- [Fernet documentation](https://cryptography.io/en/latest/fernet/) — authenticated symmetric encryption, key generation, decryption, and key-loss implications used by `qbo_oauth.py`.

### Local environment and deployment

- [Python virtual environments](https://docs.python.org/3.11/library/venv.html) — explains the isolated `.venv` used by setup instructions.
- [systemd project documentation](https://systemd.io/) — service manager concepts and links to current manuals.
- [`systemd.service` manual](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html) — unit service behavior used by the Ubuntu example.
- [`systemd.exec` manual](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html) — execution sandbox and hardening options such as `ProtectSystem` and `ReadWritePaths`.

## How to resolve a disagreement

When an example, project guide, captured sandbox payload, and vendor page appear
to disagree:

1. keep live effects disabled;
2. identify the exact environment, product/subscription, entity, minor version,
   endpoint, and payload field;
3. check the current focused vendor reference and release notes;
4. observe a sanitized sandbox request/response;
5. update a synthetic fixture and focused test;
6. update the project documentation with the confirmed boundary; and
7. commission the change with one test entity/device.

That process keeps vendor changes approachable: one verified contract, one small
test, and one documented adaptation at a time.
