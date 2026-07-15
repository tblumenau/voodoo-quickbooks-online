#!/usr/bin/env python3
"""Start the Voodoo QuickBooks Online adapter with its normal web server.

For a first local run, copy ``.env.example`` to ``.env``, keep ``DRY_RUN=true``,
and run ``python server.py``.  This file intentionally contains no integration
rules.  The application is assembled in :mod:`voodoo_quickbooks_online.app`,
and the settings come from ``.env`` or the process environment, so most
adaptations do not require changing this launcher.

Uvicorn is the ASGI web server that listens for HTTP requests.  Supplying both
TLS file settings makes it serve HTTPS directly; leaving both unset is useful
when a reverse proxy supplies HTTPS instead.
"""

from __future__ import annotations

import uvicorn

from voodoo_quickbooks_online.app import create_app
from voodoo_quickbooks_online.config import Settings


def main() -> None:
    """Load validated settings, build the FastAPI application, and serve it."""

    settings = Settings.from_env()
    uvicorn.run(
        create_app(settings),
        host=settings.server_host,
        port=settings.server_port,
        ssl_certfile=str(settings.tls_cert_file) if settings.tls_cert_file else None,
        ssl_keyfile=str(settings.tls_key_file) if settings.tls_key_file else None,
    )


if __name__ == "__main__":
    # This guard starts the server only when this file is executed directly.
    # Importing ``server`` from a test or another Python program remains safe.
    main()
