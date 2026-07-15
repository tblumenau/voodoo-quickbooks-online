from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from voodoo_quickbooks_online.config import Settings


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture
def invoice(repo_root: Path) -> dict[str, Any]:
    return json.loads((repo_root / "examples/qbo/invoice.json").read_text())


@pytest.fixture
def settings_factory(tmp_path: Path, repo_root: Path):
    def make(**overrides: Any) -> Settings:
        base = Settings(
            server_host="127.0.0.1",
            server_port=8443,
            tls_cert_file=None,
            tls_key_file=None,
            max_request_bytes=2_000_000,
            log_level="CRITICAL",
            log_file=None,
            log_payloads=False,
            inbound_auth_type="api_key",
            inbound_api_key="admin-secret",
            inbound_username="admin",
            inbound_password="admin-pass",
            inbound_bearer_token="admin-token",
            callback_auth_type="api_key",
            callback_api_key="callback-secret",
            callback_username="voodoo",
            callback_password="callback-pass",
            callback_bearer_token="callback-token",
            voodoo_base_url="https://www.voodoodevices.com/api/",
            voodoo_api_key="voodoo-secret",
            voodoo_timeout_seconds=5.0,
            voodoo_verify_tls=True,
            dry_run=True,
            rules_file=repo_root / "config/qbo_rules.yaml",
            item_map_file=repo_root / "config/item_locations.csv",
            state_db=tmp_path / "events.sqlite3",
            idempotency_processing_timeout_seconds=2,
            qbo_environment="sandbox",
            qbo_client_id="client-id",
            qbo_client_secret="client-secret",
            qbo_redirect_uri="https://example.test/oauth/qbo/callback",
            qbo_webhook_verifier_token="verifier-token",
            qbo_webhook_require_signature=True,
            qbo_minor_version=75,
            qbo_timeout_seconds=5.0,
            qbo_verify_tls=True,
            qbo_token_encryption_key=Fernet.generate_key().decode(),
            qbo_allowed_realms=(),
            qbo_worker_enabled=False,
            qbo_worker_poll_seconds=0.05,
            qbo_worker_max_attempts=3,
            qbo_worker_retry_base_seconds=1,
            qbo_oauth_state_ttl_seconds=600,
            qbo_access_token_refresh_skew_seconds=120,
            feedback_url="",
            feedback_body_mode="envelope",
            feedback_auth_type="none",
            feedback_username="",
            feedback_password="",
            feedback_bearer_token="",
            feedback_api_key_header="X-API-Key",
            feedback_api_key="",
            feedback_idempotency_header="X-Idempotency-Key",
            feedback_headers={},
            feedback_timeout_seconds=5.0,
            feedback_verify_tls=True,
        )
        return replace(base, **overrides)

    return make


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: Any = None,
        *,
        text: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload) if payload is not None else ""
        self.headers = headers or {}
        self.content = self.text.encode() if self.text else b""

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@pytest.fixture
def fake_response_class():
    return FakeResponse
