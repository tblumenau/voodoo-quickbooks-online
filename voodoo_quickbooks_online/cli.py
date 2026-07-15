"""Command-line tools for serving and safely inspecting the adapter.

The installed ``voodoo-qbo`` command arrives here.  Its ``map`` command is a
particularly useful first customization tool: it transforms saved QuickBooks
JSON locally and prints the proposed Voodoo action without calling either live
service.  ``connections`` reads only local connection metadata, while ``serve``
starts the HTTP application.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import uvicorn

from .app import create_app
from .config import Settings
from .item_map import ItemLocationMap
from .qbo_client import canonical_entity_type
from .rules import RuleSet
from .state import EventStore
from .transactions import TransactionMapper


def _load_json(path: str) -> dict[str, Any]:
    """Load one JSON object from disk and reject unsupported top-level shapes."""

    with Path(path).open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("input JSON must be an object")
    return payload


def _settings(env_file: str | None) -> Settings:
    """Load validated settings from the requested file or the default ``.env``."""

    return Settings.from_env(env_file)


def _serve(args: argparse.Namespace) -> int:
    """Build the FastAPI application and run it with the Uvicorn ASGI server."""

    settings = _settings(args.env_file)
    uvicorn.run(
        create_app(settings),
        host=settings.server_host,
        port=settings.server_port,
        ssl_certfile=str(settings.tls_cert_file) if settings.tls_cert_file else None,
        ssl_keyfile=str(settings.tls_key_file) if settings.tls_key_file else None,
    )
    return 0


def _map(args: argparse.Namespace) -> int:
    """Preview one named mapping rule against saved QBO entity JSON.

    ``realm`` is the QuickBooks company identifier used by realm-specific CSV
    rows.  ``operation`` simulates values such as Create or Update, and
    ``event-id`` gives generated correlation fields a recognizable sample value.
    This path has no QBO or Voodoo client, so it is safe for offline iteration.
    """

    settings = _settings(args.env_file)
    rules = RuleSet(settings.rules_file)
    locations = ItemLocationMap(settings.item_map_file)
    mapper = TransactionMapper(rules, locations)
    entity = _load_json(args.file)
    entity_type = canonical_entity_type(args.entity)
    selected = rules.matching(entity_type, args.operation, entity, named_rule=args.rule)
    if not selected:
        raise SystemExit("the selected rule is disabled or did not match the entity")
    mapped = mapper.map_rule(
        selected[0],
        realm_id=args.realm,
        entity_type=entity_type,
        entity=entity,
        operation=args.operation,
        event_id=args.event_id,
    )
    print(json.dumps(mapped, indent=2, sort_keys=True))
    return 0


def _connections(args: argparse.Namespace) -> int:
    """Print locally stored QBO connection expiry metadata, never token values."""

    settings = _settings(args.env_file)
    store = EventStore(settings.state_db)
    print(json.dumps(store.list_qbo_connections(), indent=2, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Describe the command-line interface and return its reusable parser."""

    parser = argparse.ArgumentParser(
        prog="voodoo-qbo",
        description="QuickBooks Online Plus/Advanced to Voodoo integration utility",
    )
    parser.add_argument("--env-file", default=None, help="path to .env (default: ./.env)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve = subparsers.add_parser("serve", help="run the HTTP adapter")
    serve.set_defaults(func=_serve)

    mapping = subparsers.add_parser("map", help="map a saved QBO entity JSON without sending")
    mapping.add_argument("--entity", required=True, help="Invoice, SalesReceipt, Estimate, etc.")
    mapping.add_argument("--rule", required=True, help="configured rule name")
    mapping.add_argument("--realm", default="SAMPLE_REALM")
    mapping.add_argument("--operation", default="Manual")
    mapping.add_argument("--event-id", default="cli-preview")
    mapping.add_argument("file")
    mapping.set_defaults(func=_map)

    connections = subparsers.add_parser("connections", help="show locally connected QBO realms")
    connections.set_defaults(func=_connections)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the selected command and return its conventional process exit code.

    ``argv`` can be supplied by tests or another Python program; normal command
    line execution leaves it as ``None`` so :mod:`argparse` reads ``sys.argv``.
    Add future subcommands in :func:`build_parser` and attach a small handler
    that follows the same integer-return convention.
    """

    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    # Converting the integer result to SystemExit gives shells the correct
    # success/failure status without changing how ``main`` is tested.
    raise SystemExit(main())
