"""Connect QuickBooks companies and keep their OAuth 2.0 tokens fresh.

OAuth lets an administrator grant this adapter limited access without sharing a
QuickBooks password.  The flow is: create a one-time state value, redirect the
browser to Intuit, validate Intuit's callback, exchange its short-lived code for
tokens, encrypt those tokens, and refresh the access token when needed.

An access token authorizes ordinary Accounting API requests and expires quickly.
A refresh token obtains new token pairs and must be protected for much longer.
Each QBO company (``realm_id``) has its own encrypted record.  The encryption
key belongs in deployment secret storage, not in this repository.
"""

from __future__ import annotations

import secrets
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken

from .config import Settings
from .errors import OAuthError, RemoteAPIError
from .state import EventStore, utc_now_iso

_AUTHORIZE_URL = "https://appcenter.intuit.com/connect/oauth2"
_TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
_ACCOUNTING_SCOPE = "com.intuit.quickbooks.accounting"


class TokenCipher:
    """Encrypt and decrypt stored OAuth tokens with a configured Fernet key.

    Fernet encryption is reversible by anyone holding the key; it is not a
    one-way hash.  Losing the key makes existing token rows unreadable, while
    disclosing both the database and key exposes the tokens.
    """

    def __init__(self, key: str):
        """Validate the configured key and prepare the Fernet implementation."""

        if not key:
            raise OAuthError("QBO_TOKEN_ENCRYPTION_KEY is not configured")
        try:
            self._fernet = Fernet(key.encode())
        except (ValueError, TypeError) as exc:
            raise OAuthError("QBO_TOKEN_ENCRYPTION_KEY is not a valid Fernet key") from exc

    def encrypt(self, value: str) -> str:
        """Return an authenticated encrypted string suitable for SQLite."""

        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str:
        """Recover one token or explain that the key/ciphertext is invalid."""

        try:
            return self._fernet.decrypt(value.encode()).decode()
        except (InvalidToken, ValueError) as exc:
            raise OAuthError("stored QuickBooks token could not be decrypted") from exc


class QBOOAuthManager:
    """Own the Intuit authorization-code and token-refresh lifecycle.

    The event store supplies one-time state and encrypted token persistence.
    A per-realm lock prevents simultaneous requests from refreshing the same
    company with an already-rotated refresh token.
    """

    def __init__(
        self,
        settings: Settings,
        store: EventStore,
        *,
        session: requests.Session | Any | None = None,
    ) -> None:
        """Store settings/state dependencies and an optionally injected session."""

        self.settings = settings
        self.store = store
        self.session = session or requests.Session()
        self._cipher: TokenCipher | None = None
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    @property
    def cipher(self) -> TokenCipher:
        """Create the token cipher only when an OAuth operation actually needs it."""

        if self._cipher is None:
            self._cipher = TokenCipher(self.settings.qbo_token_encryption_key)
        return self._cipher

    def _lock_for(self, realm_id: str) -> threading.Lock:
        """Return the shared refresh lock for one QuickBooks company."""

        with self._locks_guard:
            return self._locks.setdefault(realm_id, threading.Lock())

    def authorization_url(self) -> str:
        """Create a single-use state and return the Intuit consent URL.

        The requested scope permits QuickBooks Accounting API access.  The
        random ``state`` protects the browser redirect from cross-site request
        forgery (CSRF).  This implementation stores that raw random value in the
        local SQLite ``oauth_states`` table until it is consumed or expires; the
        database should therefore receive the same file protection as tokens.
        """

        if not self.settings.qbo_oauth_ready:
            raise OAuthError(
                "QuickBooks OAuth is not configured; set client ID, client secret, "
                "redirect URI, and token encryption key"
            )
        state = secrets.token_urlsafe(32)
        # State is intentionally single-use.  A copied or repeated callback is
        # rejected after the first successful consumption.
        self.store.create_oauth_state(state, self.settings.qbo_oauth_state_ttl_seconds)
        query = urlencode(
            {
                "client_id": self.settings.qbo_client_id,
                "response_type": "code",
                "scope": _ACCOUNTING_SCOPE,
                "redirect_uri": self.settings.qbo_redirect_uri,
                "state": state,
            }
        )
        return f"{_AUTHORIZE_URL}?{query}"

    def validate_state(self, state: str) -> None:
        """Consume a valid one-time browser state or reject the callback."""

        if not state or not self.store.consume_oauth_state(state):
            raise OAuthError("invalid or expired OAuth state")

    def _token_request(self, data: dict[str, str]) -> dict[str, Any]:
        """Exchange a code/refresh token at Intuit and validate the token pair.

        Client ID and secret authenticate the adapter itself.  The form ``data``
        selects either the authorization-code grant or refresh-token grant.
        """

        if not self.settings.qbo_client_id or not self.settings.qbo_client_secret:
            raise OAuthError("QuickBooks OAuth client credentials are not configured")
        try:
            response = self.session.post(
                _TOKEN_URL,
                auth=(self.settings.qbo_client_id, self.settings.qbo_client_secret),
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "x-include-refresh-token-hard-expires-in": "true",
                },
                data=data,
                timeout=self.settings.qbo_timeout_seconds,
                verify=self.settings.qbo_verify_tls,
            )
        except requests.RequestException as exc:
            raise RemoteAPIError("Intuit OAuth", "POST", _TOKEN_URL, None, str(exc)) from exc
        if not 200 <= response.status_code < 300:
            raise RemoteAPIError(
                "Intuit OAuth", "POST", _TOKEN_URL, response.status_code, response.text
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise OAuthError("Intuit token response was not JSON") from exc
        if not payload.get("access_token") or not payload.get("refresh_token"):
            raise OAuthError("Intuit token response omitted access_token or refresh_token")
        return payload

    def _save_token(self, realm_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Encrypt the newest token pair and atomically upsert its expiry metadata.

        Intuit may rotate the refresh token on every refresh, so both tokens are
        always replaced together.  Plaintext token values exist only in this
        process while the request is handled.
        """

        now = datetime.now(UTC)
        expires_in = int(payload.get("expires_in", 3600))
        refresh_in = payload.get("x_refresh_token_expires_in")
        hard_in = payload.get("x_refresh_token_hard_expires_in")
        record = {
            "realm_id": realm_id,
            "environment": self.settings.qbo_environment,
            "access_token": self.cipher.encrypt(str(payload["access_token"])),
            "refresh_token": self.cipher.encrypt(str(payload["refresh_token"])),
            "access_expires_at": (now + timedelta(seconds=expires_in)).isoformat(),
            "refresh_expires_at": (now + timedelta(seconds=int(refresh_in))).isoformat()
            if refresh_in is not None
            else None,
            "hard_expires_at": (now + timedelta(seconds=int(hard_in))).isoformat()
            if hard_in is not None
            else None,
            "updated_at": utc_now_iso(),
        }
        self.store.upsert_qbo_token(record)
        return record

    def exchange_code(self, code: str, realm_id: str) -> dict[str, Any]:
        """Exchange Intuit's callback code and return non-secret connection data."""

        if not code or not realm_id:
            raise OAuthError("authorization code and realm ID are required")
        payload = self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.settings.qbo_redirect_uri,
            }
        )
        record = self._save_token(realm_id, payload)
        return {
            "realm_id": realm_id,
            "environment": record["environment"],
            "access_expires_at": record["access_expires_at"],
            "refresh_expires_at": record["refresh_expires_at"],
            "hard_expires_at": record["hard_expires_at"],
        }

    def _token_is_fresh(self, record: dict[str, Any]) -> bool:
        """Check whether an access token remains valid beyond the refresh skew.

        Refreshing slightly before the exact expiry avoids starting an API call
        with a token likely to expire while the request is in flight.
        """

        expires = datetime.fromisoformat(record["access_expires_at"])
        threshold = datetime.now(UTC) + timedelta(
            seconds=self.settings.qbo_access_token_refresh_skew_seconds
        )
        return expires > threshold

    def get_access_token(self, realm_id: str, *, force_refresh: bool = False) -> str:
        """Return a decrypted usable access token, refreshing when necessary.

        The record is checked again after acquiring the realm lock because a
        different thread may have completed the refresh while this caller was
        waiting.  Environment mismatches are rejected so sandbox tokens cannot
        be sent accidentally to production, or vice versa.
        """

        record = self.store.get_qbo_token(realm_id)
        if not record:
            raise OAuthError(
                f"QuickBooks company {realm_id} is not connected; complete the OAuth flow"
            )
        if record["environment"] != self.settings.qbo_environment:
            raise OAuthError(
                f"realm {realm_id} was connected for {record['environment']}, not "
                f"{self.settings.qbo_environment}"
            )
        if not force_refresh and self._token_is_fresh(record):
            return self.cipher.decrypt(record["access_token"])

        with self._lock_for(realm_id):
            # Double-checking inside the lock avoids a second refresh with a
            # refresh token that Intuit may already have rotated.
            record = self.store.get_qbo_token(realm_id)
            if record is None:
                raise OAuthError(f"QuickBooks company {realm_id} is not connected")
            if not force_refresh and self._token_is_fresh(record):
                return self.cipher.decrypt(record["access_token"])
            refresh_token = self.cipher.decrypt(record["refresh_token"])
            payload = self._token_request(
                {"grant_type": "refresh_token", "refresh_token": refresh_token}
            )
            saved = self._save_token(realm_id, payload)
            return self.cipher.decrypt(saved["access_token"])
