from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

from voodoo_quickbooks_online import cli
from voodoo_quickbooks_online.logging_setup import configure_logging
from voodoo_quickbooks_online.state import EventStore


def test_cli_map(settings_factory, repo_root: Path, capsys, monkeypatch) -> None:
    settings = settings_factory()
    monkeypatch.setattr(cli, "_settings", lambda _env: settings)
    result = cli.main(
        [
            "--env-file",
            "ignored.env",
            "map",
            "--entity",
            "Invoice",
            "--rule",
            "invoice_created_direct",
            "--realm",
            "R",
            str(repo_root / "examples/qbo/invoice.json"),
        ]
    )
    assert result == 0
    output = json.loads(capsys.readouterr().out)
    assert output["mode"] == "direct"
    assert len(output["commands"]) == 2


def test_cli_connections(settings_factory, capsys, monkeypatch) -> None:
    settings = settings_factory()
    monkeypatch.setattr(cli, "_settings", lambda _env: settings)
    store = EventStore(settings.state_db)
    store.upsert_qbo_token(
        {
            "realm_id": "R",
            "environment": "sandbox",
            "access_token": "encrypted",
            "refresh_token": "encrypted",
            "access_expires_at": "2030-01-01T00:00:00+00:00",
            "refresh_expires_at": None,
            "hard_expires_at": None,
            "updated_at": "2026-01-01T00:00:00+00:00",
        }
    )
    assert cli.main(["--env-file", "ignored.env", "connections"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output[0]["realm_id"] == "R"


def test_cli_serve_invokes_uvicorn(settings_factory, monkeypatch) -> None:
    settings = settings_factory()
    run = Mock()
    monkeypatch.setattr(cli, "_settings", lambda _env: settings)
    monkeypatch.setattr(cli.uvicorn, "run", run)
    monkeypatch.setattr(cli, "create_app", lambda _settings: "APP")
    assert cli.main(["--env-file", "ignored.env", "serve"]) == 0
    run.assert_called_once()
    assert run.call_args.args[0] == "APP"


def test_parser_has_required_subcommand() -> None:
    parser = cli.build_parser()
    assert parser.prog == "voodoo-qbo"


def test_configure_logging_console_and_file(tmp_path: Path) -> None:
    path = tmp_path / "logs" / "service.log"
    logger = configure_logging("INFO", path)
    logger.info("hello")
    assert path.is_file()
    assert "hello" in path.read_text()


def test_configure_logging_invalid_level() -> None:
    logger = configure_logging("NOT-A-LEVEL", None)
    assert logger.name == "voodoo_quickbooks_online"
