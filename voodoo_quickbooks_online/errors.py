"""Shared exceptions for integration boundaries and unsafe mappings.

The web layer translates these focused exceptions into consistent HTTP status
codes.  Keeping remote failures and customer mapping problems distinct makes it
easy to add another API call without inventing a new error-handling path.

Remote response text is currently included in the resulting message.  Treat it
as potentially sensitive operational data when choosing logging and API access
policies.
"""

from __future__ import annotations


class RemoteAPIError(RuntimeError):
    """Describe a network failure or unsuccessful response from another service.

    ``status_code`` is ``None`` when no HTTP response arrived, for example after
    a DNS, connection, or timeout failure.  FastAPI exposes this exception as a
    502 Bad Gateway response.
    """

    def __init__(
        self,
        service: str,
        method: str,
        url: str,
        status_code: int | None,
        detail: str,
    ) -> None:
        """Capture the failed request details and build its readable message."""

        self.service = service
        self.method = method
        self.url = url
        self.status_code = status_code
        self.detail = detail
        status = f" HTTP {status_code}" if status_code is not None else ""
        super().__init__(f"{service} {method} {url} failed{status}: {detail}")


class MappingError(ValueError):
    """A QuickBooks transaction could not be converted safely (HTTP 422)."""


class OAuthError(RuntimeError):
    """QuickBooks OAuth authorization or refresh failed (HTTP 400)."""


class WebhookError(ValueError):
    """An Intuit webhook request is malformed or unsupported (HTTP 400)."""
