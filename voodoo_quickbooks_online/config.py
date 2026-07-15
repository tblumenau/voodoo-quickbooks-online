"""Load every runtime choice from environment variables in one place.

An environment variable is a named setting supplied by the shell, service
manager, or an optional ``.env`` file.  Keeping these choices in
:class:`Settings` means most deployments can change ports, credentials, mapping
files, retries, and callback behavior without editing Python. Recognized values
are parsed and validated during startup so invalid booleans, numbers, auth modes,
and required credential combinations fail before an action. Unknown environment
variable names are ignored, so compare names with ``.env.example``; logging also
normalizes an unknown level to ``INFO``.

When adding a setting, update the dataclass, :meth:`Settings.from_env`, the
example environment file, and its tests/documentation together.  That small
pattern keeps new adaptations discoverable.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

_TRUE = {"1", "true", "yes", "on", "y"}
_FALSE = {"0", "false", "no", "off", "n"}
_AUTH_TYPES = {"none", "api_key", "basic", "bearer"}
_FEEDBACK_AUTH_TYPES = _AUTH_TYPES


def _bool_env(name: str, default: bool) -> bool:
    """Read a friendly true/false spelling or use ``default`` when it is empty."""

    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ValueError(f"{name} must be a boolean")


def _int_env(name: str, default: int, *, minimum: int | None = None) -> int:
    """Read an integer setting and optionally enforce its smallest safe value."""

    raw = os.getenv(name)
    try:
        value = default if raw is None or not raw.strip() else int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _float_env(name: str, default: float, *, minimum: float | None = None) -> float:
    """Read a decimal-number setting and optionally enforce a minimum."""

    raw = os.getenv(name)
    try:
        value = default if raw is None or not raw.strip() else float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _optional_path(value: str | None) -> Path | None:
    """Turn a non-empty path string into a ``Path``, expanding a leading ``~``."""

    return Path(value).expanduser() if value and value.strip() else None


def _auth_type(name: str, default: str, allowed: set[str]) -> str:
    """Read an authentication mode and list valid choices when it is unknown."""

    value = os.getenv(name, default).strip().lower()
    if value not in allowed:
        raise ValueError(f"{name} must be one of: {', '.join(sorted(allowed))}")
    return value


def _csv_env(name: str) -> tuple[str, ...]:
    """Split a comma-separated setting into trimmed, non-empty values."""

    return tuple(value.strip() for value in os.getenv(name, "").split(",") if value.strip())


def _headers_env(name: str) -> dict[str, str]:
    """Read optional HTTP headers from a flat JSON object.

    JSON is used because header values may themselves contain punctuation that
    would be ambiguous in a comma-separated string.
    """

    raw = os.getenv(name, "").strip()
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} must be valid JSON") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return {str(key): str(item) for key, item in value.items()}


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated runtime configuration for the complete adapter.

    Top-level attributes cannot be reassigned after construction, making ordinary
    sharing among web requests and the background worker predictable. The
    ``feedback_headers`` dictionary remains a mutable nested object and should be
    treated as read-only. Fields are grouped by the boundary they control so a
    novice can quickly find the relevant customization area.
    """

    # Web listener, optional direct HTTPS, and inbound request-size protection.
    server_host: str
    server_port: int
    tls_cert_file: Path | None
    tls_key_file: Path | None
    max_request_bytes: int

    # Human-readable operational logging.  Payload logging is separately gated
    # because QBO entities may contain customer and financial information.
    log_level: str
    log_file: Path | None
    log_payloads: bool

    # Authentication for administrative API and OAuth-connect routes.
    inbound_auth_type: str
    inbound_api_key: str
    inbound_username: str
    inbound_password: str
    inbound_bearer_token: str

    # Independent authentication for callbacks sent to this adapter by Voodoo.
    callback_auth_type: str
    callback_api_key: str
    callback_username: str
    callback_password: str
    callback_bearer_token: str

    # Outbound Voodoo connection and the safe, no-network dry-run switch.
    voodoo_base_url: str
    voodoo_api_key: str
    voodoo_timeout_seconds: float
    voodoo_verify_tls: bool
    dry_run: bool

    # Customer-owned rules/map files and local SQLite state.
    rules_file: Path
    item_map_file: Path
    state_db: Path
    idempotency_processing_timeout_seconds: int

    # Intuit application, Accounting API, OAuth, and webhook settings.
    qbo_environment: str
    qbo_client_id: str
    qbo_client_secret: str
    qbo_redirect_uri: str
    qbo_webhook_verifier_token: str
    qbo_webhook_require_signature: bool
    qbo_minor_version: int
    qbo_timeout_seconds: float
    qbo_verify_tls: bool
    qbo_token_encryption_key: str
    qbo_allowed_realms: tuple[str, ...]

    # Durable webhook worker cadence and retry policy.
    qbo_worker_enabled: bool
    qbo_worker_poll_seconds: float
    qbo_worker_max_attempts: int
    qbo_worker_retry_base_seconds: int
    qbo_oauth_state_ttl_seconds: int
    qbo_access_token_refresh_skew_seconds: int

    # Optional closed-loop delivery of Voodoo callbacks to customer middleware.
    feedback_url: str
    feedback_body_mode: str
    feedback_auth_type: str
    feedback_username: str
    feedback_password: str
    feedback_bearer_token: str
    feedback_api_key_header: str
    feedback_api_key: str
    feedback_idempotency_header: str
    feedback_headers: dict[str, str]
    feedback_timeout_seconds: float
    feedback_verify_tls: bool

    @classmethod
    def from_env(cls, env_file: str | Path | None = None) -> Settings:
        """Load an environment file, apply defaults, and validate the result.

        Existing process variables take precedence because ``override=False``.
        This is useful with systemd, containers, and secret managers: a local
        ``.env`` may provide ordinary defaults while the deployment injects
        sensitive values.  When ``env_file`` is omitted, ``./.env`` is used.
        """

        load_dotenv(dotenv_path=env_file or ".env", override=False)

        # Client methods append paths such as ``orders/``.  Normalizing the one
        # separator here prevents subtle malformed URLs throughout the client.
        base_url = (
            os.getenv("VOODOO_API_BASE_URL")
            or os.getenv("VOODOO_BASE_URL")
            or "https://www.voodoodevices.com/api/"
        ).strip()
        if not base_url.endswith("/"):
            base_url += "/"

        cert = _optional_path(os.getenv("TLS_CERT_FILE"))
        key = _optional_path(os.getenv("TLS_KEY_FILE"))
        # A certificate without its private key (or vice versa) cannot start an
        # HTTPS listener, so explain the pair before Uvicorn is launched.
        if bool(cert) != bool(key):
            raise ValueError("TLS_CERT_FILE and TLS_KEY_FILE must be set together")

        environment = os.getenv("QBO_ENVIRONMENT", "sandbox").strip().lower()
        if environment not in {"sandbox", "production"}:
            raise ValueError("QBO_ENVIRONMENT must be sandbox or production")

        feedback_body_mode = os.getenv("FEEDBACK_BODY_MODE", "envelope").strip().lower()
        if feedback_body_mode not in {"envelope", "raw"}:
            raise ValueError("FEEDBACK_BODY_MODE must be envelope or raw")

        port = _int_env("SERVER_PORT", 8443, minimum=1)
        if port > 65535:
            raise ValueError("SERVER_PORT cannot exceed 65535")

        settings = cls(
            server_host=os.getenv("SERVER_HOST", "0.0.0.0").strip(),
            server_port=port,
            tls_cert_file=cert,
            tls_key_file=key,
            max_request_bytes=_int_env("MAX_REQUEST_BYTES", 2_000_000, minimum=1024),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
            log_file=_optional_path(os.getenv("LOG_FILE", "var/voodoo-qbo.log")),
            log_payloads=_bool_env("LOG_PAYLOADS", False),
            inbound_auth_type=_auth_type("INBOUND_AUTH_TYPE", "api_key", _AUTH_TYPES),
            inbound_api_key=os.getenv("INBOUND_API_KEY", "").strip(),
            inbound_username=os.getenv("INBOUND_USERNAME", "qbo-admin").strip(),
            inbound_password=os.getenv("INBOUND_PASSWORD", "").strip(),
            inbound_bearer_token=os.getenv("INBOUND_BEARER_TOKEN", "").strip(),
            callback_auth_type=_auth_type("CALLBACK_AUTH_TYPE", "api_key", _AUTH_TYPES),
            callback_api_key=(
                os.getenv("VOODOO_CALLBACK_API_KEY") or os.getenv("CALLBACK_API_KEY") or ""
            ).strip(),
            callback_username=os.getenv("CALLBACK_USERNAME", "voodoo").strip(),
            callback_password=os.getenv("CALLBACK_PASSWORD", "").strip(),
            callback_bearer_token=os.getenv("CALLBACK_BEARER_TOKEN", "").strip(),
            voodoo_base_url=base_url,
            voodoo_api_key=os.getenv("VOODOO_API_KEY", "").strip(),
            voodoo_timeout_seconds=_float_env("VOODOO_TIMEOUT_SECONDS", 20.0, minimum=0.1),
            voodoo_verify_tls=_bool_env("VOODOO_VERIFY_TLS", True),
            dry_run=_bool_env("DRY_RUN", False),
            rules_file=Path(os.getenv("QBO_RULES_FILE", "config/qbo_rules.yaml")).expanduser(),
            item_map_file=Path(
                os.getenv("QBO_ITEM_MAP_FILE", "config/item_locations.csv")
            ).expanduser(),
            state_db=Path(os.getenv("STATE_DB", "var/events.sqlite3")).expanduser(),
            idempotency_processing_timeout_seconds=_int_env(
                "IDEMPOTENCY_PROCESSING_TIMEOUT_SECONDS", 300, minimum=1
            ),
            qbo_environment=environment,
            qbo_client_id=os.getenv("QBO_CLIENT_ID", "").strip(),
            qbo_client_secret=os.getenv("QBO_CLIENT_SECRET", "").strip(),
            qbo_redirect_uri=os.getenv("QBO_REDIRECT_URI", "").strip(),
            qbo_webhook_verifier_token=os.getenv("QBO_WEBHOOK_VERIFIER_TOKEN", "").strip(),
            qbo_webhook_require_signature=_bool_env("QBO_WEBHOOK_REQUIRE_SIGNATURE", True),
            qbo_minor_version=_int_env("QBO_MINOR_VERSION", 75, minimum=75),
            qbo_timeout_seconds=_float_env("QBO_TIMEOUT_SECONDS", 30.0, minimum=0.1),
            qbo_verify_tls=_bool_env("QBO_VERIFY_TLS", True),
            qbo_token_encryption_key=os.getenv("QBO_TOKEN_ENCRYPTION_KEY", "").strip(),
            qbo_allowed_realms=_csv_env("QBO_ALLOWED_REALMS"),
            qbo_worker_enabled=_bool_env("QBO_WORKER_ENABLED", True),
            qbo_worker_poll_seconds=_float_env("QBO_WORKER_POLL_SECONDS", 0.5, minimum=0.05),
            qbo_worker_max_attempts=_int_env("QBO_WORKER_MAX_ATTEMPTS", 6, minimum=1),
            qbo_worker_retry_base_seconds=_int_env("QBO_WORKER_RETRY_BASE_SECONDS", 10, minimum=1),
            qbo_oauth_state_ttl_seconds=_int_env("QBO_OAUTH_STATE_TTL_SECONDS", 600, minimum=60),
            qbo_access_token_refresh_skew_seconds=_int_env(
                "QBO_ACCESS_TOKEN_REFRESH_SKEW_SECONDS", 120, minimum=0
            ),
            feedback_url=os.getenv("FEEDBACK_URL", "").strip(),
            feedback_body_mode=feedback_body_mode,
            feedback_auth_type=_auth_type("FEEDBACK_AUTH_TYPE", "none", _FEEDBACK_AUTH_TYPES),
            feedback_username=os.getenv("FEEDBACK_USERNAME", "").strip(),
            feedback_password=os.getenv("FEEDBACK_PASSWORD", "").strip(),
            feedback_bearer_token=os.getenv("FEEDBACK_BEARER_TOKEN", "").strip(),
            feedback_api_key_header=os.getenv("FEEDBACK_API_KEY_HEADER", "X-API-Key").strip(),
            feedback_api_key=os.getenv("FEEDBACK_API_KEY", "").strip(),
            feedback_idempotency_header=os.getenv(
                "FEEDBACK_IDEMPOTENCY_HEADER", "X-Idempotency-Key"
            ).strip(),
            feedback_headers=_headers_env("FEEDBACK_HEADERS_JSON"),
            feedback_timeout_seconds=_float_env("FEEDBACK_TIMEOUT_SECONDS", 20.0, minimum=0.1),
            feedback_verify_tls=_bool_env("FEEDBACK_VERIFY_TLS", True),
        )
        settings.validate_credentials()
        return settings

    def validate_credentials(self) -> None:
        """Ensure every selected static auth mode has the secret material it needs.

        Validation is intentionally early.  An API-key-protected service with a
        blank key should fail startup instead of silently denying every request
        or, worse, weakening authentication.
        """

        self._validate_static_auth(
            "INBOUND",
            self.inbound_auth_type,
            self.inbound_api_key,
            self.inbound_username,
            self.inbound_password,
            self.inbound_bearer_token,
        )
        self._validate_static_auth(
            "CALLBACK",
            self.callback_auth_type,
            self.callback_api_key,
            self.callback_username,
            self.callback_password,
            self.callback_bearer_token,
        )
        self._validate_static_auth(
            "FEEDBACK",
            self.feedback_auth_type,
            self.feedback_api_key,
            self.feedback_username,
            self.feedback_password,
            self.feedback_bearer_token,
            optional=True,
        )

    @staticmethod
    def _validate_static_auth(
        prefix: str,
        mode: str,
        api_key: str,
        username: str,
        password: str,
        bearer_token: str,
        *,
        optional: bool = False,
    ) -> None:
        """Apply the credential requirements shared by inbound/feedback modes."""

        if optional and mode == "none":
            return
        if mode == "api_key" and not api_key:
            raise ValueError(f"{prefix}_API_KEY is required for {prefix}_AUTH_TYPE=api_key")
        if mode == "basic" and not (username and password):
            raise ValueError(f"{prefix}_USERNAME and {prefix}_PASSWORD are required for basic auth")
        if mode == "bearer" and not bearer_token:
            raise ValueError(f"{prefix}_BEARER_TOKEN is required for bearer auth")

    @property
    def voodoo_ready(self) -> bool:
        """Whether Voodoo work can run live or be simulated safely in dry run."""

        return bool(self.voodoo_api_key) or self.dry_run

    @property
    def qbo_oauth_ready(self) -> bool:
        """Whether all settings needed to begin Intuit OAuth are present."""

        return bool(
            self.qbo_client_id
            and self.qbo_client_secret
            and self.qbo_redirect_uri
            and self.qbo_token_encryption_key
        )

    @property
    def qbo_webhook_ready(self) -> bool:
        """Whether webhook verification is configured or explicitly disabled."""

        return bool(self.qbo_webhook_verifier_token) or not self.qbo_webhook_require_signature

    @property
    def feedback_enabled(self) -> bool:
        """Whether Voodoo callbacks have a customer-selected forwarding URL."""

        return bool(self.feedback_url)
