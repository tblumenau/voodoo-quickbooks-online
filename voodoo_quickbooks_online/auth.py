"""Check credentials on requests entering the adapter.

FastAPI presents request headers as a mapping.  This module turns those headers
into one small :class:`AuthResult`, leaving the web middleware to construct a
consistent HTTP 401 response.  The mode is selected in ``.env``, so a site can
switch among API key, HTTP Basic, Bearer, or explicitly disabled authentication
without editing every endpoint.

These checks protect inbound administrative and Voodoo callback requests.
Credentials used when this adapter calls Voodoo, Intuit, or customer middleware
are separate and live in the HTTP client modules.
"""

from __future__ import annotations

import base64
import binascii
import hmac
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AuthResult:
    """Describe whether a request may continue and how to challenge it.

    ``challenge`` becomes the optional ``WWW-Authenticate`` response header for
    Basic and Bearer authentication failures.
    """

    allowed: bool
    detail: str = ""
    challenge: str | None = None


def _value(headers: Mapping[str, str], name: str) -> str:
    """Read one header without assuming that its mapping is case-sensitive."""

    wanted = name.lower()
    for key, value in headers.items():
        if str(key).lower() == wanted:
            return str(value).strip()
    return ""


def _equal(left: str, right: str) -> bool:
    """Compare non-empty secrets without leaking useful timing differences."""

    return bool(left and right) and hmac.compare_digest(left.encode(), right.encode())


def authenticate_headers(
    headers: Mapping[str, str],
    *,
    auth_type: str,
    api_key: str = "",
    username: str = "",
    password: str = "",
    bearer_token: str = "",
) -> AuthResult:
    """Validate headers using the configured static authentication mode.

    A failed check returns a reason instead of raising, allowing middleware to
    produce the same response shape for every protected route.  Supporting an
    additional inbound scheme is intentionally localized here and in settings
    validation rather than spread across the route handlers.
    """

    mode = (auth_type or "none").strip().lower()
    if mode == "none":
        return AuthResult(True)

    if mode == "api_key":
        # Several common spellings are accepted to make existing middleware
        # easier to connect.  They all compare with the same configured secret.
        supplied = (
            _value(headers, "X-API-Key")
            or _value(headers, "X-QBO-Voodoo-Key")
            or _value(headers, "API-KEY")
        )
        if _equal(supplied, api_key):
            return AuthResult(True)
        return AuthResult(False, "missing or invalid API key")

    authorization = _value(headers, "Authorization")
    scheme, _, credentials = authorization.partition(" ")

    if mode == "bearer":
        if scheme.lower() == "bearer" and _equal(credentials.strip(), bearer_token):
            return AuthResult(True)
        return AuthResult(False, "missing or invalid bearer token", 'Bearer realm="voodoo-qbo"')

    if mode == "basic":
        challenge = 'Basic realm="voodoo-qbo"'
        if scheme.lower() != "basic" or not credentials:
            return AuthResult(False, "missing HTTP Basic credentials", challenge)
        try:
            # Basic credentials are Base64-encoded ``username:password``.  This
            # is encoding, not encryption, so production requests still need TLS.
            decoded = base64.b64decode(credentials, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return AuthResult(False, "invalid HTTP Basic credentials", challenge)
        supplied_user, separator, supplied_password = decoded.partition(":")
        if separator and _equal(supplied_user, username) and _equal(supplied_password, password):
            return AuthResult(True)
        return AuthResult(False, "invalid HTTP Basic credentials", challenge)

    return AuthResult(False, f"unsupported authentication type: {mode}")
