from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from voodoo_quickbooks_online.errors import WebhookError
from voodoo_quickbooks_online.qbo_webhooks import parse_intuit_webhook, verify_intuit_signature


def test_signature_accepts_exact_body() -> None:
    body = b'{"hello":"world"}'
    signature = base64.b64encode(hmac.new(b"token", body, hashlib.sha256).digest()).decode()
    assert verify_intuit_signature(body, signature, "token")
    assert not verify_intuit_signature(body + b"\n", signature, "token")


@pytest.mark.parametrize("signature,token", [("", "token"), ("x", ""), ("x", "token")])
def test_signature_rejects_invalid_inputs(signature: str, token: str) -> None:
    assert not verify_intuit_signature(b"{}", signature, token)


def test_parse_current_cloud_events(repo_root) -> None:
    events = parse_intuit_webhook(
        (repo_root / "examples/qbo/webhook_cloudevents.json").read_bytes()
    )
    assert len(events) == 2
    assert events[0].entity_type == "Invoice"
    assert events[0].operation == "Create"
    assert events[0].event_key.startswith("intuit:")
    assert events[1].entity_type == "Item"
    assert events[1].operation == "Update"


def test_parse_cloud_event_without_id_uses_hash() -> None:
    body = json.dumps(
        [{"type": "qbo.invoice.deleted.v1", "intuitaccountid": "R", "intuitentityid": "1"}]
    ).encode()
    event = parse_intuit_webhook(body)[0]
    assert event.operation == "Delete"
    assert event.event_key.startswith("intuit:sha256:")


@pytest.mark.parametrize(
    "event_type,operation",
    [
        ("qbo.invoice.created.v1", "Create"),
        ("qbo.invoice.updated.v1", "Update"),
        ("qbo.invoice.deleted.v1", "Delete"),
        ("qbo.invoice.voided.v1", "Void"),
        ("qbo.invoice.emailed.v1", "Emailed"),
        ("qbo.customer.merged.v1", "Merge"),
    ],
)
def test_parse_cloud_event_operations(event_type: str, operation: str) -> None:
    # Customer is intentionally unsupported by the QBO client but the webhook
    # parser preserves unknown entity names for skip/audit behavior.
    payload = [{"type": event_type, "intuitaccountid": "R", "intuitentityid": "1", "id": "E"}]
    assert parse_intuit_webhook(json.dumps(payload).encode())[0].operation == operation


def test_parse_legacy(repo_root) -> None:
    event = parse_intuit_webhook((repo_root / "examples/qbo/webhook_legacy.json").read_bytes())[0]
    assert event.realm_id == "123456789012345"
    assert event.entity_type == "Invoice"
    assert event.operation == "Create"


@pytest.mark.parametrize("body", [b"", b"[]not-json", b"1", b"{}", b"[]"])
def test_bad_webhooks_raise(body: bytes) -> None:
    with pytest.raises(WebhookError):
        parse_intuit_webhook(body)


def test_missing_cloud_event_ids_raise() -> None:
    payload = [{"id": "E", "type": "qbo.invoice.created.v1", "intuitaccountid": "R"}]
    with pytest.raises(WebhookError):
        parse_intuit_webhook(json.dumps(payload).encode())
