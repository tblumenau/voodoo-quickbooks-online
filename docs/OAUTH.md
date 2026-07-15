# OAuth 2.0: connecting a QuickBooks company

OAuth is the part of the integration that lets a QuickBooks administrator say,
“this adapter may read this company.” It avoids giving the adapter the person's
QuickBooks password. Intuit gives the adapter short-lived and renewable tokens
instead.

The name sounds more complicated than the day-to-day task. For this project you
configure four values, follow one Intuit approval screen, and let the adapter
handle token exchange and refresh automatically.

## What you will accomplish

By the end of the connection flow:

- Intuit knows which developer application is requesting access;
- a QuickBooks administrator has selected and approved a company;
- the adapter has stored that company's `realmId`;
- access and refresh tokens are encrypted in the local SQLite database; and
- QBO API calls can ask the OAuth manager for a current access token.

You do not need to paste an access token into `.env`, write refresh code, or
repeat authorization every hour.

## A one-minute mental model

```text
administrator asks adapter to connect
        -> adapter creates one-time state and redirects to Intuit
        -> administrator signs in and approves one company
        -> Intuit redirects back with a short-lived code
        -> adapter exchanges code for access + refresh tokens
        -> adapter encrypts and stores the tokens in SQLite
        -> later QBO calls refresh them automatically when needed
```

The important pieces are:

| Term | Plain-language meaning |
|---|---|
| **Client ID** | Public identifier for the Intuit developer application. |
| **Client secret** | Secret proving the adapter is that application. |
| **Redirect URI** | Exact adapter URL Intuit returns the browser to after approval. |
| **Authorization code** | Short-lived, one-use value returned after approval. |
| **Access token** | Short-lived credential attached to QBO API requests. |
| **Refresh token** | Longer-lived credential used to obtain a new access token. |
| **Scope** | Permission category requested by the application. This sample requests QBO accounting access. |
| **Realm ID** | Intuit's stable identifier for a QuickBooks company. |
| **State** | Random one-use value that links the callback to the connection attempt and helps prevent request forgery. |

OAuth authorizes access to QuickBooks. It is separate from the adapter's own
`INBOUND_AUTH_TYPE`, which decides who may call administrative adapter routes.

## Before connecting

Complete these prerequisites:

1. create an application in the Intuit Developer portal;
2. add the `com.intuit.quickbooks.accounting` scope;
3. register the exact redirect URI used by this adapter;
4. copy the client ID and client secret into `.env`;
5. generate a stable token-encryption key; and
6. make the callback URL reachable from the administrator's browser.

The related settings are:

```env
QBO_ENVIRONMENT=sandbox
QBO_CLIENT_ID=replace-with-intuit-client-id
QBO_CLIENT_SECRET=replace-with-intuit-client-secret
QBO_REDIRECT_URI=https://qbo-voodoo.example.com:8443/oauth/qbo/callback
QBO_TOKEN_ENCRYPTION_KEY=replace-with-generated-fernet-key
```

The redirect URI in `.env`, the URI registered with Intuit, and the real public
URL must match exactly. Scheme (`http` or `https`), host, port, path, and trailing
slash all matter. A mismatch is one of the most common OAuth setup problems and
is easy to correct by making those three values identical.

Use `QBO_ENVIRONMENT=sandbox` with sandbox credentials and a sandbox company.
Sandbox and production credentials and tokens are not interchangeable.

## Generate the token-encryption key

Run:

```bash
python scripts/generate_fernet_key.py
```

The command prints a Fernet key. Put the complete line in `.env`:

```env
QBO_TOKEN_ENCRYPTION_KEY=the-generated-value
```

This key encrypts token values before they enter SQLite. Keep the same key across
restarts. If the database remains but the key changes, the stored tokens cannot
be decrypted; the straightforward recovery is to restore the original key or
delete the local connection and authorize the company again.

For production, store the key using the host's secret-management approach and
restrict access to both the environment file and SQLite database. Back them up
as one security unit. The database alone does not reveal usable token strings,
and the key alone contains no tokens.

## Start the connection under API-key authentication

By default, `/oauth/qbo/connect` is an administrative route protected by
`INBOUND_API_KEY`. Typing that URL into a normal browser does not add the header,
so first ask the endpoint for its Intuit redirect with `curl`:

```bash
curl --include \
  --header 'X-API-Key: replace-with-your-inbound-key' \
  https://qbo-voodoo.example.com:8443/oauth/qbo/connect
```

The response is `307 Temporary Redirect` and includes a long `Location:` header
beginning with:

```text
https://appcenter.intuit.com/connect/oauth2?...
```

Copy the entire `Location` value into a browser. The URL contains a newly created
single-use state value, so copy it as one line and use it promptly.

If an authenticating reverse proxy supplies administrative identity, or if you
use Basic/bearer authentication with suitable browser tooling, the exact way you
begin the route can differ. The underlying OAuth steps remain the same.

Do not disable administrative authentication on a public listener merely to
make the browser step convenient. For a strictly local learning exercise,
`INBOUND_AUTH_TYPE=none` is an explicit option only when the service is bound to
`127.0.0.1` and no untrusted user can reach it.

## Approve the QuickBooks company

Intuit asks the administrator to sign in, choose a company, and approve access.
After approval, Intuit redirects the browser to `QBO_REDIRECT_URI` with:

- `code`, the short-lived authorization code;
- `state`, the one-use value created by the adapter; and
- `realmId`, the selected QuickBooks company identifier.

The callback route is not protected by the inbound API key because Intuit must
reach it through the browser redirect. Instead, the adapter consumes the stored
state and rejects a missing, expired, already-used, or unknown value.

This implementation stores the random state value in SQLite until it is used or
expires. It does **not** store only a hash of the state. Protect the SQLite file
as operational security data. The state is short-lived and single-use, but it
still should not be exposed unnecessarily.

On success, the browser receives JSON similar to:

```json
{
  "connected": true,
  "realm_id": "123456789012345",
  "environment": "sandbox",
  "access_expires_at": "2026-07-15T16:00:00+00:00",
  "refresh_expires_at": "2026-10-13T15:00:00+00:00",
  "hard_expires_at": null
}
```

The response deliberately contains expiry metadata, not token values.

## Confirm the connection

List local connections:

```bash
curl \
  --header 'X-API-Key: replace-with-your-inbound-key' \
  https://qbo-voodoo.example.com:8443/v1/qbo/connections
```

Or, from an activated environment in the repository:

```bash
voodoo-qbo --env-file .env connections
```

The list is safe to use for operational checks because it omits encrypted token
columns. Copy the `realm_id` into `QBO_ALLOWED_REALMS` when moving to production:

```env
QBO_ALLOWED_REALMS=123456789012345
```

For more than one approved company, separate IDs with commas. Each company has
its own independent token record.

## What automatic refresh does

Before a QBO request, `QBOOAuthManager.get_access_token()` reads the company's
token record. If the access token will remain valid beyond the configured skew,
it decrypts and returns it. Otherwise it:

1. takes an in-process lock for that realm;
2. reads the record again in case another thread already refreshed it;
3. decrypts the refresh token;
4. requests a new token pair from Intuit;
5. encrypts and stores the latest access **and** refresh token together; and
6. returns the new access token to the QBO client.

The skew is controlled by:

```env
QBO_ACCESS_TOKEN_REFRESH_SKEW_SECONDS=120
```

Refreshing slightly before expiry avoids starting a QBO request with a token
that expires in transit. If QBO unexpectedly returns HTTP `401`, the QBO client
forces one refresh and retries that request once.

Intuit may rotate the refresh token during refresh. That is why both token values
are stored atomically every time; keeping an older refresh token would eventually
break the connection.

The per-realm lock coordinates threads in this one Python process. If you adapt
the service to run multiple worker processes or hosts, use a shared refresh lock
or centralized token service so two processes do not refresh the same realm at
the same time.

## Disconnecting and revoking access

Delete a local connection with:

```bash
curl --request DELETE \
  --header 'X-API-Key: replace-with-your-inbound-key' \
  https://qbo-voodoo.example.com:8443/v1/qbo/connections/123456789012345
```

This removes encrypted token rows from this adapter. It does not call Intuit's
revocation endpoint and does not remove the administrator's consent in Intuit.
For a complete disconnection, also remove or revoke the app from the appropriate
Intuit/QuickBooks application-management interface.

Reconnecting later is simple: begin `/oauth/qbo/connect` again and approve the
company. The new token record replaces a record for the same realm.

## Common problems and the smallest fix

### Intuit says the redirect URI is invalid

Compare the URI character-for-character in the Intuit app, `.env`, and browser
address. Correct the mismatch, restart the adapter if `.env` changed, and begin
a new connection attempt.

### The connect endpoint returns `401`

The administrative credential was missing or incorrect. With the default mode,
use `curl` with `X-API-Key`, then copy the returned `Location` URL into a browser.

### The callback says state is invalid or expired

Begin again at `/oauth/qbo/connect`. State values are single-use and expire after
`QBO_OAUTH_STATE_TTL_SECONDS`; an old callback URL cannot safely be replayed.

### The callback succeeds for the wrong environment

Stop and check `QBO_ENVIRONMENT`, Intuit application credentials, and the chosen
company. Delete the local record, set all values to the intended environment,
restart, and authorize again.

### A stored token cannot be decrypted

Restore the Fernet key that created it. If that key is intentionally gone,
delete the local connection and complete authorization again. Do not try to edit
encrypted token text manually.

### Refresh fails

Check the error's Intuit transaction ID, the configured client credentials,
network/TLS access, application consent, and refresh-token expiry. A deliberate
reconnection is often the cleanest recovery after consent or credentials change.

## Where to customize OAuth behavior

Most implementations only edit `.env`. If a customer needs a deeper change, the
code is separated into small roles:

| Change | File and starting point |
|---|---|
| Environment, client values, redirect URI, timeouts, TLS checks | `.env` and `voodoo_quickbooks_online/config.py` |
| Authorization URL, state handling, token exchange, refresh policy | `voodoo_quickbooks_online/qbo_oauth.py` |
| Encrypted token and state persistence | `voodoo_quickbooks_online/state.py` |
| OAuth routes and access boundary | `voodoo_quickbooks_online/app.py` |
| QBO request retry after `401` | `voodoo_quickbooks_online/qbo_client.py` |

Keep token values out of logs, errors, screenshots, support tickets, and source
control while experimenting. Everything else in the flow can be repeated safely
with a sandbox company, which makes OAuth changes much less intimidating than
they first appear.
