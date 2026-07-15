"""HTTP clients for the systems on the other side of this adapter.

:class:`VoodooClient` sends device and order actions to Voodoo Robotics.
:class:`FeedbackClient` optionally forwards Voodoo callbacks to a
customer-selected API or middleware service.  Keeping transport details here
lets mapping and route code speak in business actions, and gives integrators one
obvious place to add a proxy, header, endpoint, or response convention.

Network failures become :class:`~voodoo_quickbooks_online.errors.RemoteAPIError`
so the web/worker layers can record and report them consistently.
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
from .models import DeviceCommand, VoodooOrder


class _ThreadLocalSession:
    """Provide one reusable :mod:`requests` session per worker thread.

    Reusing sessions keeps TCP/TLS connections warm.  A session is not shared
    across the web and background threads, avoiding unsafe concurrent mutation.
    Only GET/HEAD/OPTIONS and idempotent DELETE receive automatic HTTP retries;
    POST is deliberately excluded because it can light a device or change an
    order.  Higher-level event handling decides when such work may be retried.
    """

    def __init__(self) -> None:
        """Create thread-local storage; build the actual session on first use."""

        self._local = threading.local()

    def get(self) -> requests.Session:
        """Return this thread's pooled session with bounded safe-method retries."""

        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            retry = Retry(
                total=2,
                connect=2,
                read=0,
                status=2,
                backoff_factor=0.25,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=frozenset({"GET", "HEAD", "OPTIONS", "DELETE"}),
                raise_on_status=False,
            )
            adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=20)
            session.mount("http://", adapter)
            session.mount("https://", adapter)
            self._local.session = session
        return session


class VoodooClient:
    """Send normalized device commands and Orders API actions to Voodoo.

    Public methods are small business operations.  :meth:`_request` owns shared
    authentication, timeout, TLS verification, dry-run, response parsing, and
    error behavior, so a related Voodoo operation is easy to add consistently.
    """

    def __init__(self, settings: Settings):
        """Copy Voodoo connection settings and prepare per-thread sessions."""

        self.base_url = settings.voodoo_base_url
        self.api_key = settings.voodoo_api_key
        self.timeout = settings.voodoo_timeout_seconds
        self.verify_tls = settings.voodoo_verify_tls
        self.dry_run = settings.dry_run
        self._sessions = _ThreadLocalSession()

    def _url(self, path: str) -> str:
        """Join a relative path to the base URL normalized by ``Settings``."""

        return self.base_url + path.lstrip("/")

    def _headers(self) -> dict[str, str]:
        """Build Voodoo headers or explain a missing API key before live work."""

        if not self.api_key and not self.dry_run:
            raise RemoteAPIError(
                "Voodoo", "CONFIG", self.base_url, None, "VOODOO_API_KEY is not configured"
            )
        return {
            "API-KEY": self.api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any | None = None,
        ignore_statuses: set[int] | None = None,
    ) -> dict[str, Any]:
        """Perform one Voodoo request and return a predictable result dictionary.

        Dry-run mode performs no network call and returns the proposed method,
        URL, and JSON for inspection.  Live 2xx responses are normalized whether
        their body is JSON, text, or empty.  Network and other HTTP failures
        raise ``RemoteAPIError`` unless the status is explicitly ignorable.
        """

        url = self._url(path)
        if self.dry_run:
            return {"dry_run": True, "method": method.upper(), "url": url, "json": json_body}
        try:
            response = self._sessions.get().request(
                method,
                url,
                headers=self._headers(),
                json=json_body,
                timeout=self.timeout,
                verify=self.verify_tls,
            )
        except requests.RequestException as exc:
            raise RemoteAPIError("Voodoo", method.upper(), url, None, str(exc)) from exc
        if ignore_statuses and response.status_code in ignore_statuses:
            return {"status_code": response.status_code, "ignored": True, "body": response.text}
        if not 200 <= response.status_code < 300:
            raise RemoteAPIError("Voodoo", method.upper(), url, response.status_code, response.text)
        if not response.content:
            return {"status_code": response.status_code}
        try:
            body = response.json()
        except ValueError:
            body = response.text
        return {"status_code": response.status_code, "body": body}

    def send_command(self, command: DeviceCommand) -> dict[str, Any]:
        """Send one command to an exact device or a Voodoo Location Alias.

        An exact device ID belongs in the singular endpoint URL.  A Location
        Alias remains in the JSON sent to the plural endpoint.  Containing that
        distinction here lets mappings simply choose either target field.
        """

        payload = command.to_voodoo_payload()
        path = f"device/{quote(command.device_id, safe=':')}/" if command.device_id else "devices/"
        return self._request("POST", path, json_body=payload)

    def delete_order(self, order_number: str, *, ignore_missing: bool = True) -> dict[str, Any]:
        """Delete an order, optionally treating an absent order as already done."""

        ignored = {404} if ignore_missing else None
        return self._request(
            "DELETE", f"orders/{quote(order_number, safe='')}/", ignore_statuses=ignored
        )

    def create_order(self, order: VoodooOrder) -> dict[str, Any]:
        """Create one already-validated Voodoo Order."""

        return self._request("POST", "orders/", json_body=order.to_voodoo_payload())

    def launch_order(self, order_number: str) -> dict[str, Any]:
        """Launch an existing order so its picking workflow can begin."""

        return self._request("POST", f"orders/{quote(order_number, safe='')}/launch/")

    def abort_order(self, order_number: str) -> dict[str, Any]:
        """Abort an active Voodoo Order."""

        return self._request("POST", f"orders/{quote(order_number, safe='')}/abort/")

    def sync_order(
        self, order: VoodooOrder, *, replace_existing: bool, launch: bool
    ) -> dict[str, Any]:
        """Delete/create/launch an order according to two independent switches.

        Results retain each completed step for readable dry runs and support.
        Unlike direct command batches, these steps do not each have a separate
        local idempotency claim.  If a later step fails, a worker retry repeats
        the configured sequence; stable order numbers and optional replacement
        are what make the normal sample flow converge.
        """

        result: dict[str, Any] = {"order_number": order.order_number}
        if replace_existing:
            result["delete"] = self.delete_order(order.order_number, ignore_missing=True)
        result["create"] = self.create_order(order)
        if launch:
            result["launch"] = self.launch_order(order.order_number)
        return result


class FeedbackClient:
    """Optionally forward closed-loop events to customer middleware.

    QuickBooks Online has no native pick-task entity. The default behavior is to
    retain callback history locally. Forwarding is deliberately generic so a
    customer can update a CRM, WMS, ticketing system, or their own QBO app.
    """

    def __init__(self, settings: Settings):
        """Copy the optional destination, body, authentication, and TLS settings."""

        self.url = settings.feedback_url
        self.body_mode = settings.feedback_body_mode
        self.auth_type = settings.feedback_auth_type
        self.username = settings.feedback_username
        self.password = settings.feedback_password
        self.bearer = settings.feedback_bearer_token
        self.api_key_header = settings.feedback_api_key_header
        self.api_key = settings.feedback_api_key
        self.idempotency_header = settings.feedback_idempotency_header
        self.extra_headers = settings.feedback_headers
        self.timeout = settings.feedback_timeout_seconds
        self.verify_tls = settings.feedback_verify_tls
        self._sessions = _ThreadLocalSession()

    def forward(self, envelope: dict[str, Any], event_key: str) -> dict[str, Any]:
        """Forward one callback or report that forwarding is disabled.

        ``envelope`` mode sends adapter metadata with the original callback;
        ``raw`` sends only ``envelope["payload"]`` for an endpoint expecting the
        Voodoo shape.  The configured idempotency header lets receiving
        middleware deduplicate the same callback independently.  Adding a
        customer-specific body transformation can remain localized here.
        """

        if not self.url:
            return {"enabled": False}
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        headers.update(self.extra_headers)
        if self.idempotency_header:
            headers[self.idempotency_header] = event_key
        auth = None
        if self.auth_type == "api_key":
            headers[self.api_key_header] = self.api_key
        elif self.auth_type == "bearer":
            headers["Authorization"] = f"Bearer {self.bearer}"
        elif self.auth_type == "basic":
            auth = (self.username, self.password)
        body = envelope["payload"] if self.body_mode == "raw" else envelope
        try:
            response = self._sessions.get().post(
                self.url,
                headers=headers,
                auth=auth,
                json=body,
                timeout=self.timeout,
                verify=self.verify_tls,
            )
        except requests.RequestException as exc:
            raise RemoteAPIError("Feedback", "POST", self.url, None, str(exc)) from exc
        if not 200 <= response.status_code < 300:
            raise RemoteAPIError("Feedback", "POST", self.url, response.status_code, response.text)
        try:
            response_body: Any = response.json() if response.content else None
        except ValueError:
            response_body = response.text
        return {"enabled": True, "status_code": response.status_code, "body": response_body}
