"""Verify and normalize notifications sent by Intuit webhooks.

A webhook is an HTTP notification that something changed.  It is not the full
QuickBooks transaction; the worker later fetches the current entity through the
Accounting API.  Intuit currently sends CloudEvents-style arrays, while older
accounts/examples may use ``eventNotifications``.  Both forms become the same
:class:`QBOChangeEvent` used by the durable queue.

When signature enforcement is enabled, verification must use the exact raw
request bytes. Parsing and re-serializing JSON first can change whitespace or key
ordering and invalidate a legitimate signature. The parser remains separate so
isolated tests can intentionally parse synthetic unsigned data.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any

from .errors import WebhookError
from .qbo_client import canonical_entity_type
from .state import payload_hash


@dataclass(frozen=True, slots=True)
class QBOChangeEvent:
    """One normalized reference to a changed QBO entity.

    ``event_key`` recognizes repeat delivery, ``realm_id`` identifies the QBO
    company, and ``raw`` retains the original per-entity notification for audit.
    ``entity_id`` is fetched later because webhook data is not authoritative.
    """

    event_key: str
    realm_id: str
    entity_type: str
    entity_id: str
    operation: str
    event_time: str | None
    raw: dict[str, Any]


def verify_intuit_signature(raw_body: bytes, signature: str, verifier_token: str) -> bool:
    """Validate Intuit's Base64-encoded HMAC-SHA256 signature over exact bytes.

    HMAC proves that a sender knowing the verifier token signed this body.
    ``compare_digest`` avoids leaking useful timing differences.  The verifier
    token is a webhook secret and is unrelated to OAuth access/refresh tokens.
    """

    if not signature or not verifier_token:
        return False
    digest = hmac.new(verifier_token.encode(), raw_body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, signature.strip())


def _canonical_or_original(name: str) -> str:
    """Canonicalize supported entities while preserving unknown names for audit."""

    try:
        return canonical_entity_type(name)
    except ValueError:
        cleaned = "".join(ch for ch in name if ch.isalnum())
        return cleaned or name


def _operation_from_type(event_type: str) -> tuple[str, str]:
    """Parse a CloudEvent type such as ``qbo.invoice.created.v1``."""

    # Keeping this small operation table explicit makes a newly observed Intuit
    # operation easy to review and add without weakening the parser.
    parts = event_type.lower().split(".")
    if len(parts) >= 4 and parts[0] == "qbo":
        entity = _canonical_or_original(parts[1])
        operation_map = {
            "created": "Create",
            "updated": "Update",
            "deleted": "Delete",
            "voided": "Void",
            "emailed": "Emailed",
            "merged": "Merge",
        }
        return entity, operation_map.get(parts[2], parts[2].title())
    raise WebhookError(f"unrecognized Intuit CloudEvent type {event_type!r}")


def _parse_cloud_events(payload: list[Any]) -> list[QBOChangeEvent]:
    """Normalize Intuit's current CloudEvents array into queue-ready events."""

    if not payload:
        raise WebhookError("CloudEvents webhook array is empty")
    result: list[QBOChangeEvent] = []
    for index, item in enumerate(payload):
        if not isinstance(item, dict):
            raise WebhookError(f"webhook array element {index} is not an object")
        event_type = str(item.get("type") or "")
        entity_type, operation = _operation_from_type(event_type)
        realm_id = str(item.get("intuitaccountid") or "").strip()
        entity_id = str(item.get("intuitentityid") or "").strip()
        if not realm_id or not entity_id:
            raise WebhookError(f"CloudEvent {index} is missing intuitaccountid or intuitentityid")
        event_id = str(item.get("id") or "").strip()
        # Intuit IDs are the clearest duplicate key.  A deterministic payload
        # hash preserves that protection for synthetic/older events without one.
        event_key = f"intuit:{event_id}" if event_id else f"intuit:sha256:{payload_hash(item)}"
        result.append(
            QBOChangeEvent(
                event_key=event_key,
                realm_id=realm_id,
                entity_type=entity_type,
                entity_id=entity_id,
                operation=operation,
                event_time=str(item.get("time") or "") or None,
                raw=item,
            )
        )
    return result


def _parse_legacy(payload: dict[str, Any]) -> list[QBOChangeEvent]:
    """Normalize the older nested ``eventNotifications`` representation."""

    notifications = payload.get("eventNotifications")
    if not isinstance(notifications, list):
        raise WebhookError("webhook is neither a CloudEvents array nor a legacy notification")
    result: list[QBOChangeEvent] = []
    for notification in notifications:
        if not isinstance(notification, dict):
            continue
        realm_id = str(notification.get("realmId") or "").strip()
        event = notification.get("dataChangeEvent") or {}
        entities = event.get("entities") if isinstance(event, dict) else None
        if not realm_id or not isinstance(entities, list):
            continue
        for entity in entities:
            if not isinstance(entity, dict):
                continue
            entity_type = _canonical_or_original(str(entity.get("name") or ""))
            entity_id = str(entity.get("id") or "").strip()
            operation = str(entity.get("operation") or "Unknown").title()
            event_time = str(entity.get("lastUpdated") or "") or None
            if not entity_type or not entity_id:
                continue
            basis = {
                "realm_id": realm_id,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "operation": operation,
                "event_time": event_time,
            }
            result.append(
                # Legacy records do not carry a globally useful event ID.  Hash
                # stable identity/time fields so redelivery gets the same key.
                QBOChangeEvent(
                    event_key=f"intuit-legacy:sha256:{payload_hash(basis)}",
                    realm_id=realm_id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    operation=operation,
                    event_time=event_time,
                    raw=entity,
                )
            )
    if not result:
        raise WebhookError("legacy webhook contained no usable entities")
    return result


def parse_intuit_webhook(raw_body: bytes) -> list[QBOChangeEvent]:
    """Decode accepted UTF-8 JSON and dispatch its current or legacy shape.

    Production callers should verify the signature *before* invoking this parser.
    Keeping those steps separate also permits explicit local parsing tests with
    synthetic payloads and the route's documented lab-only unsigned mode.
    """

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebhookError("webhook body is not valid UTF-8 JSON") from exc
    if isinstance(payload, list):
        return _parse_cloud_events(payload)
    if isinstance(payload, dict):
        return _parse_legacy(payload)
    raise WebhookError("webhook body must be an object or array")
