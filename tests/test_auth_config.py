from __future__ import annotations

import base64
from pathlib import Path

import pytest

from voodoo_quickbooks_online.auth import authenticate_headers
from voodoo_quickbooks_online.config import Settings


def test_auth_none() -> None:
    assert authenticate_headers({}, auth_type="none").allowed


def test_auth_api_key() -> None:
    assert authenticate_headers({"X-API-Key": "abc"}, auth_type="api_key", api_key="abc").allowed
    assert authenticate_headers({"API-KEY": "abc"}, auth_type="api_key", api_key="abc").allowed
    assert not authenticate_headers({}, auth_type="api_key", api_key="abc").allowed


def test_auth_bearer() -> None:
    assert authenticate_headers(
        {"Authorization": "Bearer token"}, auth_type="bearer", bearer_token="token"
    ).allowed
    denied = authenticate_headers({}, auth_type="bearer", bearer_token="token")
    assert not denied.allowed and denied.challenge.startswith("Bearer")


def test_auth_basic() -> None:
    encoded = base64.b64encode(b"u:p").decode()
    assert authenticate_headers(
        {"Authorization": f"Basic {encoded}"},
        auth_type="basic",
        username="u",
        password="p",
    ).allowed
    assert not authenticate_headers(
        {"Authorization": "Basic bad"},
        auth_type="basic",
        username="u",
        password="p",
    ).allowed


def test_settings_from_env(monkeypatch, tmp_path: Path, repo_root: Path) -> None:
    monkeypatch.chdir(repo_root)
    monkeypatch.setenv("INBOUND_API_KEY", "admin")
    monkeypatch.setenv("VOODOO_CALLBACK_API_KEY", "callback")
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("QBO_WORKER_ENABLED", "false")
    monkeypatch.setenv("QBO_WEBHOOK_REQUIRE_SIGNATURE", "false")
    monkeypatch.setenv("STATE_DB", str(tmp_path / "state.sqlite3"))
    settings = Settings.from_env(env_file=tmp_path / "missing.env")
    assert settings.server_port == 8443
    assert settings.qbo_minor_version == 75
    assert settings.dry_run
    assert settings.voodoo_base_url.endswith("/")
    assert settings.qbo_webhook_ready


def test_settings_rejects_bad_values(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("INBOUND_API_KEY", "admin")
    monkeypatch.setenv("VOODOO_CALLBACK_API_KEY", "callback")
    monkeypatch.setenv("QBO_ENVIRONMENT", "other")
    with pytest.raises(ValueError, match="sandbox or production"):
        Settings.from_env(env_file=tmp_path / "missing.env")


def test_settings_requires_auth_credentials(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("INBOUND_AUTH_TYPE", "api_key")
    monkeypatch.delenv("INBOUND_API_KEY", raising=False)
    monkeypatch.setenv("CALLBACK_AUTH_TYPE", "none")
    with pytest.raises(ValueError, match="INBOUND_API_KEY"):
        Settings.from_env(env_file=tmp_path / "missing.env")


def test_settings_tls_pair(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("INBOUND_AUTH_TYPE", "none")
    monkeypatch.setenv("CALLBACK_AUTH_TYPE", "none")
    monkeypatch.setenv("TLS_CERT_FILE", "/tmp/cert.pem")
    monkeypatch.delenv("TLS_KEY_FILE", raising=False)
    with pytest.raises(ValueError, match="must be set together"):
        Settings.from_env(env_file=tmp_path / "missing.env")


def test_settings_properties(settings_factory) -> None:
    settings = settings_factory()
    assert settings.voodoo_ready
    assert settings.qbo_oauth_ready
    assert settings.qbo_webhook_ready
    assert not settings.feedback_enabled
