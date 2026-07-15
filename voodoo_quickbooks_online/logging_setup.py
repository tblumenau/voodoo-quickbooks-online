"""Set up readable console logging and optional file logging.

The adapter uses Python's root logger so application modules and HTTP libraries
share one timestamped format.  Changing ``LOG_LEVEL`` or ``LOG_FILE`` is usually
enough to adapt logging for a site.  ``LOG_PAYLOADS`` is a separate setting and
should remain off unless sensitive transaction content is intentionally needed
for short-term troubleshooting.

The included file handler does not rotate files.  Long-running deployments
should use operating-system rotation or replace it with a rotating handler so a
busy integration cannot fill the disk.
"""

from __future__ import annotations

import logging
from pathlib import Path


def configure_logging(level_name: str, log_file: Path | None) -> logging.Logger:
    """Configure process-wide console/file handlers and return the app logger.

    Familiar levels such as ``DEBUG`` and ``INFO`` are accepted; an unknown
    name safely falls back to ``INFO``.  Calling this function clears existing
    root handlers, which is convenient for the standalone service.  An
    application embedding this package may prefer to adapt that behavior.
    """

    level = getattr(logging, (level_name or "INFO").upper(), logging.INFO)
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(formatter)
    root.addHandler(console)

    if log_file:
        # Parent directories are created automatically, so changing the log
        # location normally requires only one environment setting.
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_file)
        handler.setLevel(level)
        handler.setFormatter(formatter)
        root.addHandler(handler)

    return logging.getLogger("voodoo_quickbooks_online")
