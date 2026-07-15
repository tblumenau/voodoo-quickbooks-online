"""Read current entities from the QuickBooks Online Accounting API.

Webhooks tell the adapter *what changed* but do not supply a complete business
object.  This client uses the connected company's OAuth bearer token to fetch
the current entity before mapping it.  It also exposes QBO query and Change Data
Capture (CDC) calls used by reconciliation tools.

Transport behavior—sandbox/production URLs, token refresh, API minor version,
timeouts, TLS, bounded retries, and Intuit troubleshooting IDs—is contained
here so mapping code remains approachable and network-free.
"""

from __future__ import annotations

import threading
from typing import Any
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import Settings
from .errors import RemoteAPIError
from .qbo_oauth import QBOOAuthManager

_SUPPORTED_ENTITIES = {
    "bill": "Bill",
    "estimate": "Estimate",
    "invoice": "Invoice",
    "item": "Item",
    "purchase": "Purchase",
    "purchaseorder": "PurchaseOrder",
    "salesreceipt": "SalesReceipt",
}


def canonical_entity_type(value: str) -> str:
    """Normalize a friendly entity spelling to the QBO API's canonical name.

    Spaces and punctuation are ignored, so ``Purchase Order`` and
    ``purchaseorder`` both become ``PurchaseOrder``.  Adding an entity starts in
    ``_SUPPORTED_ENTITIES`` but may also require line extraction/rule support if
    its JSON shape differs from the existing transaction types.
    """

    key = "".join(ch for ch in value if ch.isalnum()).lower()
    if key not in _SUPPORTED_ENTITIES:
        raise ValueError(
            f"unsupported QBO entity {value!r}; supported: "
            + ", ".join(sorted(_SUPPORTED_ENTITIES.values()))
        )
    return _SUPPORTED_ENTITIES[key]


class QBOClient:
    """Authenticated, read-oriented access to one or more QBO companies.

    A QuickBooks company is identified by its ``realm_id``.  The OAuth manager
    supplies the matching token; this client then scopes every API path to that
    realm.  An optional session is injectable for tests or specialized hosts.
    """

    def __init__(
        self,
        settings: Settings,
        oauth: QBOOAuthManager,
        *,
        session: requests.Session | Any | None = None,
    ) -> None:
        """Select the sandbox/production API and store transport dependencies."""

        self.settings = settings
        self.oauth = oauth
        self.base_url = (
            "https://sandbox-quickbooks.api.intuit.com"
            if settings.qbo_environment == "sandbox"
            else "https://quickbooks.api.intuit.com"
        )
        self._local = threading.local()
        self._provided_session = session

    def _session(self) -> requests.Session | Any:
        """Return a thread-local pooled session with bounded read retries.

        QBO reads may safely retry connection failures, HTTP 429 rate limits,
        and selected transient 5xx responses.  ``Retry-After`` is respected.
        Mutating HTTP methods are intentionally not enabled here.
        """

        if self._provided_session is not None:
            return self._provided_session
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            retry = Retry(
                total=3,
                connect=3,
                read=2,
                status=3,
                backoff_factor=0.5,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=frozenset({"GET", "HEAD", "OPTIONS"}),
                respect_retry_after_header=True,
                raise_on_status=False,
            )
            adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=20)
            session.mount("https://", adapter)
            self._local.session = session
        return session

    def _request(
        self,
        realm_id: str,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        retry_auth: bool = True,
    ) -> dict[str, Any]:
        """Perform one authenticated QBO request and return its JSON object.

        ``minorversion`` selects Intuit's backwards-compatible API feature set.
        A 401 triggers exactly one forced token refresh and replay.  Other
        failures include Intuit's transaction ID when available, which is useful
        when correlating logs with Intuit support.
        """

        token = self.oauth.get_access_token(realm_id)
        url = f"{self.base_url}{path}"
        request_params = dict(params or {})
        request_params.setdefault("minorversion", self.settings.qbo_minor_version)
        try:
            response = self._session().request(
                method,
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                },
                params=request_params,
                timeout=self.settings.qbo_timeout_seconds,
                verify=self.settings.qbo_verify_tls,
            )
        except requests.RequestException as exc:
            raise RemoteAPIError("QuickBooks Online", method, url, None, str(exc)) from exc
        if response.status_code == 401 and retry_auth:
            # A token may have been revoked or expired earlier than its local
            # timestamp.  Force one refresh, but never recurse indefinitely.
            self.oauth.get_access_token(realm_id, force_refresh=True)
            return self._request(realm_id, method, path, params=params, retry_auth=False)
        if not 200 <= response.status_code < 300:
            intuit_tid = response.headers.get("intuit_tid") or response.headers.get("intuit-t-id")
            detail = response.text
            if intuit_tid:
                detail = f"{detail} (intuit_tid={intuit_tid})"
            raise RemoteAPIError("QuickBooks Online", method, url, response.status_code, detail)
        try:
            return response.json()
        except ValueError as exc:
            raise RemoteAPIError(
                "QuickBooks Online", method, url, response.status_code, "response was not JSON"
            ) from exc

    def get_entity(self, realm_id: str, entity_type: str, entity_id: str) -> dict[str, Any]:
        """Fetch one supported entity and unwrap it from QBO's response envelope."""

        canonical = canonical_entity_type(entity_type)
        path_name = canonical.lower()
        payload = self._request(
            realm_id,
            "GET",
            f"/v3/company/{quote(realm_id, safe='')}/{path_name}/{quote(str(entity_id), safe='')}",
        )
        entity = payload.get(canonical)
        if not isinstance(entity, dict):
            raise RemoteAPIError(
                "QuickBooks Online",
                "GET",
                f"{self.base_url}/v3/company/{realm_id}/{path_name}/{entity_id}",
                200,
                f"response did not contain {canonical}",
            )
        return entity

    def get_item(self, realm_id: str, item_id: str) -> dict[str, Any]:
        """Fetch Item details used to enrich transaction lines with SKU/type."""

        return self.get_entity(realm_id, "Item", item_id)

    def query(self, realm_id: str, statement: str) -> dict[str, Any]:
        """Run a caller-supplied QBO query statement for the selected company."""

        return self._request(
            realm_id,
            "GET",
            f"/v3/company/{quote(realm_id, safe='')}/query",
            params={"query": statement},
        )

    def cdc(self, realm_id: str, entities: list[str], changed_since: str) -> dict[str, Any]:
        """Return QBO Change Data Capture results after a supplied watermark.

        CDC is a reconciliation aid for changes inside Intuit's history window;
        choosing and persisting a last-successful watermark remains an operator
        or scheduler responsibility.
        """

        canonical = [canonical_entity_type(entity) for entity in entities]
        return self._request(
            realm_id,
            "GET",
            f"/v3/company/{quote(realm_id, safe='')}/cdc",
            params={"entities": ",".join(canonical), "changedSince": changed_since},
        )
