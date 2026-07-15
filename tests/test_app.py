from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path

from fastapi.testclient import TestClient

from voodoo_quickbooks_online.app import create_app
from voodoo_quickbooks_online.item_map import ItemLocationMap
from voodoo_quickbooks_online.rules import RuleSet
from voodoo_quickbooks_online.state import EventStore
from voodoo_quickbooks_online.transactions import TransactionMapper


class Voodoo:
    def __init__(self):
        self.commands = []
        self.actions = []

    def send_command(self, command):
        self.commands.append(command)
        return {"ok": True, "target": command.device_id or command.location}

    def sync_order(self, order, *, replace_existing, launch):
        self.actions.append(("sync", order.order_number, replace_existing, launch))
        return {"order_number": order.order_number}

    def launch_order(self, number):
        self.actions.append(("launch", number))
        return {"ok": True}

    def abort_order(self, number):
        self.actions.append(("abort", number))
        return {"ok": True}

    def delete_order(self, number, *, ignore_missing=True):
        self.actions.append(("delete", number, ignore_missing))
        return {"ok": True}


class Feedback:
    def __init__(self):
        self.calls = []

    def forward(self, envelope, event_key):
        self.calls.append((envelope, event_key))
        return {"enabled": False}


class OAuth:
    def __init__(self):
        self.validated = []
        self.exchanged = []

    def authorization_url(self):
        return "https://appcenter.intuit.com/connect/oauth2?state=abc"

    def validate_state(self, state):
        self.validated.append(state)

    def exchange_code(self, code, realm_id):
        self.exchanged.append((code, realm_id))
        return {"realm_id": realm_id}


class QBO:
    def __init__(self, invoice, cdc=None):
        self.invoice = invoice
        self.cdc_payload = cdc or {"CDCResponse": []}
        self.calls = []

    def get_entity(self, realm, entity_type, entity_id):
        self.calls.append((realm, entity_type, entity_id))
        return self.invoice

    def cdc(self, realm, entities, changed_since):
        self.calls.append(("cdc", realm, entities, changed_since))
        return self.cdc_payload


def _client(settings_factory, repo_root: Path, invoice, **setting_overrides):
    settings = settings_factory(**setting_overrides)
    store = EventStore(settings.state_db)
    voodoo = Voodoo()
    feedback = Feedback()
    oauth = OAuth()
    qbo = QBO(invoice)
    rules = RuleSet(repo_root / "config/qbo_rules.yaml")
    locations = ItemLocationMap(repo_root / "config/item_locations.csv")
    mapper = TransactionMapper(rules, locations)
    app = create_app(
        settings,
        voodoo_client=voodoo,
        feedback_client=feedback,
        event_store=store,
        oauth_manager=oauth,
        qbo_client=qbo,
        rule_set=rules,
        item_map=locations,
        transaction_mapper=mapper,
    )
    return TestClient(app), app, voodoo, feedback, oauth, qbo, store


def test_health_and_auth(settings_factory, repo_root, invoice) -> None:
    client, *_ = _client(settings_factory, repo_root, invoice)
    assert client.get("/healthz").status_code == 200
    assert client.get("/v1/config").status_code == 401
    response = client.get("/v1/config", headers={"X-API-Key": "admin-secret"})
    assert response.status_code == 200
    assert response.json()["minor_version"] == 75


def test_request_size_limit(settings_factory, repo_root, invoice) -> None:
    client, *_ = _client(settings_factory, repo_root, invoice, max_request_bytes=1024)
    response = client.post(
        "/v1/commands",
        headers={"X-API-Key": "admin-secret", "Content-Length": "2000"},
        content=b"{}",
    )
    assert response.status_code == 413


def test_direct_commands_and_replay(settings_factory, repo_root, invoice) -> None:
    client, _, voodoo, *_ = _client(settings_factory, repo_root, invoice)
    payload = {
        "event_id": "E",
        "commands": [{"device_id": "D1", "line1": "Hello", "quantity": 2}],
    }
    headers = {"X-API-Key": "admin-secret"}
    first = client.post("/v1/commands", headers=headers, json=payload)
    assert first.status_code == 200
    assert first.json()["duplicate"] is False
    second = client.post("/v1/commands", headers=headers, json=payload)
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert len(voodoo.commands) == 1


def test_idempotency_conflict(settings_factory, repo_root, invoice) -> None:
    client, *_ = _client(settings_factory, repo_root, invoice)
    headers = {"X-API-Key": "admin-secret", "X-Idempotency-Key": "same"}
    assert (
        client.post(
            "/v1/commands", headers=headers, json={"commands": [{"device_id": "D1"}]}
        ).status_code
        == 200
    )
    response = client.post(
        "/v1/commands", headers=headers, json={"commands": [{"device_id": "D2"}]}
    )
    assert response.status_code == 409


def test_order_routes(settings_factory, repo_root, invoice) -> None:
    client, _, voodoo, *_ = _client(settings_factory, repo_root, invoice)
    headers = {"X-API-Key": "admin-secret"}
    payload = {
        "event_id": "O",
        "order": {
            "order_number": "QBO-R-1",
            "items": [{"SKU": "A", "ordered_quantity": 1}],
        },
        "replace_existing": True,
        "launch": False,
    }
    assert client.post("/v1/orders/sync", headers=headers, json=payload).status_code == 200
    assert client.post("/v1/orders/QBO-R-1/launch", headers=headers, json={}).status_code == 200
    assert client.post("/v1/orders/QBO-R-1/abort", headers=headers, json={}).status_code == 200
    assert client.delete("/v1/orders/QBO-R-1", headers=headers).status_code == 200
    assert [action[0] for action in voodoo.actions] == ["sync", "launch", "abort", "delete"]


def test_oauth_routes(settings_factory, repo_root, invoice) -> None:
    client, _, _, _, oauth, _, _ = _client(settings_factory, repo_root, invoice)
    connect = client.get(
        "/oauth/qbo/connect", headers={"X-API-Key": "admin-secret"}, follow_redirects=False
    )
    assert connect.status_code == 307
    callback = client.get("/oauth/qbo/callback?code=c&state=s&realmId=R")
    assert callback.status_code == 200
    assert oauth.validated == ["s"]
    assert oauth.exchanged == [("c", "R")]


def test_webhook_signature_and_queue(settings_factory, repo_root, invoice) -> None:
    client, _, _, _, _, _, store = _client(settings_factory, repo_root, invoice)
    body = (repo_root / "examples/qbo/webhook_cloudevents.json").read_bytes()
    signature = base64.b64encode(
        hmac.new(b"verifier-token", body, hashlib.sha256).digest()
    ).decode()
    bad = client.post(
        "/v1/qbo/webhooks",
        headers={"intuit-signature": "bad", "Content-Type": "application/json"},
        content=body,
    )
    assert bad.status_code == 401
    good = client.post(
        "/v1/qbo/webhooks",
        headers={"intuit-signature": signature, "Content-Type": "application/json"},
        content=body,
    )
    assert good.status_code == 200
    assert good.json()["enqueued"] == 2
    duplicate = client.post(
        "/v1/qbo/webhooks",
        headers={"intuit-signature": signature, "Content-Type": "application/json"},
        content=body,
    )
    assert duplicate.json()["duplicates"] == 2
    assert len(store.recent_qbo_jobs()) == 2


def test_webhook_realm_allowlist(settings_factory, repo_root, invoice) -> None:
    client, *_ = _client(settings_factory, repo_root, invoice, qbo_allowed_realms=("OTHER",))
    body = (repo_root / "examples/qbo/webhook_cloudevents.json").read_bytes()
    signature = base64.b64encode(
        hmac.new(b"verifier-token", body, hashlib.sha256).digest()
    ).decode()
    response = client.post(
        "/v1/qbo/webhooks", headers={"intuit-signature": signature}, content=body
    )
    assert response.json()["discarded"] == 2


def test_manual_qbo_process_and_map(settings_factory, repo_root, invoice) -> None:
    client, _, voodoo, _, _, qbo, _ = _client(settings_factory, repo_root, invoice)
    headers = {"X-API-Key": "admin-secret"}
    processed = client.post(
        "/v1/qbo/entities/R/Invoice/239/process",
        headers=headers,
        json={"rule": "invoice_created_direct", "operation": "Manual", "event_id": "M"},
    )
    assert processed.status_code == 200
    assert len(voodoo.commands) == 2
    assert qbo.calls[0] == ("R", "Invoice", "239")
    mapped = client.post(
        "/v1/qbo/map/Invoice?realm_id=R&rule=invoice_created_direct&operation=Manual",
        headers=headers,
        json=invoice,
    )
    assert mapped.status_code == 200
    assert mapped.json()["mode"] == "direct"


def test_cdc_extract_and_enqueue(settings_factory, repo_root, invoice) -> None:
    cdc = json.loads((repo_root / "examples/qbo/cdc_response.json").read_text())
    client, app, *_ = _client(settings_factory, repo_root, invoice)
    app.state.qbo.cdc_payload = cdc
    response = client.post(
        "/v1/qbo/cdc/R",
        headers={"X-API-Key": "admin-secret"},
        json={
            "entities": ["Invoice", "Item"],
            "changed_since": "2026-07-14T00:00:00Z",
            "process": True,
        },
    )
    assert response.status_code == 200
    assert response.json()["record_count"] == 2
    assert response.json()["enqueued"] == 2


def test_callbacks_auth_forward_and_duplicate(settings_factory, repo_root, invoice) -> None:
    client, _, _, feedback, *_ = _client(settings_factory, repo_root, invoice)
    payload = {"acknack": "ack", "voodoo_nonce": "N", "quantity": 2}
    assert client.post("/v1/callbacks/voodoo", json=payload).status_code == 401
    headers = {"X-API-Key": "callback-secret"}
    first = client.post("/v1/callbacks/voodoo", headers=headers, json=payload)
    assert first.status_code == 200
    assert first.json()["duplicate"] is False
    second = client.post("/v1/callbacks/voodoo", headers=headers, json=payload)
    assert second.json()["duplicate"] is True
    assert len(feedback.calls) == 1
    get = client.get(
        "/v1/callbacks/voodoo?acknack=nack&voodoo_nonce=N2&quantity=3",
        headers=headers,
    )
    assert get.status_code == 200
    assert feedback.calls[-1][0]["payload"]["quantity"] == 3


def test_recent_and_process_one(settings_factory, repo_root, invoice) -> None:
    client, *_ = _client(settings_factory, repo_root, invoice)
    headers = {"X-API-Key": "admin-secret"}
    assert client.get("/v1/events/recent", headers=headers).status_code == 200
    assert client.get("/v1/qbo/jobs/recent", headers=headers).status_code == 200
    assert client.post("/v1/qbo/jobs/process-one", headers=headers).json() == {"processed": False}
