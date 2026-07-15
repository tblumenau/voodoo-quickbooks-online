from __future__ import annotations

import pytest

from voodoo_quickbooks_online.clients import FeedbackClient, VoodooClient
from voodoo_quickbooks_online.errors import RemoteAPIError
from voodoo_quickbooks_online.models import DeviceCommand, VoodooOrder


class Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.responses.pop(0)

    def post(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.responses.pop(0)


class Sessions:
    def __init__(self, session):
        self.session = session

    def get(self):
        return self.session


def test_voodoo_dry_run_device_and_location(settings_factory) -> None:
    client = VoodooClient(settings_factory(dry_run=True))
    result = client.send_command(DeviceCommand(device_id="D:1", line1="Hello"))
    assert result["url"].endswith("device/D:1/")
    result = client.send_command(DeviceCommand(location="PICK-A"))
    assert result["url"].endswith("devices/")
    assert result["json"]["location"] == "PICK-A"


def test_voodoo_dry_run_order_lifecycle(settings_factory) -> None:
    client = VoodooClient(settings_factory(dry_run=True))
    order = VoodooOrder(order_number="O 1", items=[{"SKU": "A", "ordered_quantity": 1}])
    result = client.sync_order(order, replace_existing=True, launch=True)
    assert result["delete"]["method"] == "DELETE"
    assert result["create"]["method"] == "POST"
    assert result["launch"]["url"].endswith("orders/O%201/launch/")


def test_voodoo_http_success_and_non_json(settings_factory, fake_response_class) -> None:
    settings = settings_factory(dry_run=False)
    client = VoodooClient(settings)
    session = Session(
        [fake_response_class(200, {"ok": True}), fake_response_class(204, None, text="")]
    )
    client._sessions = Sessions(session)
    assert client.send_command(DeviceCommand(device_id="D"))["body"] == {"ok": True}
    assert client.abort_order("O")["status_code"] == 204


def test_voodoo_ignore_missing_and_error(settings_factory, fake_response_class) -> None:
    client = VoodooClient(settings_factory(dry_run=False))
    session = Session(
        [
            fake_response_class(404, {"detail": "missing"}),
            fake_response_class(500, {"detail": "bad"}),
        ]
    )
    client._sessions = Sessions(session)
    assert client.delete_order("O")["ignored"] is True
    with pytest.raises(RemoteAPIError):
        client.launch_order("O")


def test_voodoo_requires_api_key(settings_factory) -> None:
    client = VoodooClient(settings_factory(dry_run=False, voodoo_api_key=""))
    with pytest.raises(RemoteAPIError):
        client._headers()


def test_feedback_disabled(settings_factory) -> None:
    assert FeedbackClient(settings_factory()).forward({"payload": {}}, "E") == {"enabled": False}


def test_feedback_api_key_envelope(settings_factory, fake_response_class) -> None:
    settings = settings_factory(
        feedback_url="https://customer.example/callback",
        feedback_auth_type="api_key",
        feedback_api_key="key",
        feedback_headers={"X-Custom": "value"},
    )
    client = FeedbackClient(settings)
    session = Session([fake_response_class(202, {"accepted": True})])
    client._sessions = Sessions(session)
    result = client.forward({"payload": {"acknack": "ack"}, "source": "voodoo"}, "E")
    assert result["status_code"] == 202
    _, kwargs = session.calls[0]
    assert kwargs["headers"]["X-API-Key"] == "key"
    assert kwargs["headers"]["X-Idempotency-Key"] == "E"
    assert kwargs["json"]["source"] == "voodoo"


def test_feedback_raw_basic(settings_factory, fake_response_class) -> None:
    settings = settings_factory(
        feedback_url="https://customer.example/callback",
        feedback_body_mode="raw",
        feedback_auth_type="basic",
        feedback_username="u",
        feedback_password="p",
    )
    client = FeedbackClient(settings)
    session = Session([fake_response_class(200, ValueError("not json"), text="OK")])
    client._sessions = Sessions(session)
    result = client.forward({"payload": {"acknack": "ack"}}, "E")
    assert result["body"] == "OK"
    _, kwargs = session.calls[0]
    assert kwargs["auth"] == ("u", "p")
    assert kwargs["json"] == {"acknack": "ack"}


def test_feedback_error(settings_factory, fake_response_class) -> None:
    client = FeedbackClient(settings_factory(feedback_url="https://customer.example"))
    client._sessions = Sessions(Session([fake_response_class(400, {"bad": True})]))
    with pytest.raises(RemoteAPIError):
        client.forward({"payload": {}}, "E")
