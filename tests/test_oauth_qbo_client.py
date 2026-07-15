from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet

from voodoo_quickbooks_online.errors import OAuthError, RemoteAPIError
from voodoo_quickbooks_online.qbo_client import QBOClient, canonical_entity_type
from voodoo_quickbooks_online.qbo_oauth import QBOOAuthManager, TokenCipher
from voodoo_quickbooks_online.state import EventStore


class Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, *args, **kwargs):
        self.calls.append(("post", args, kwargs))
        return self.responses.pop(0)

    def request(self, *args, **kwargs):
        self.calls.append(("request", args, kwargs))
        return self.responses.pop(0)


def test_token_cipher_round_trip() -> None:
    cipher = TokenCipher(Fernet.generate_key().decode())
    encrypted = cipher.encrypt("secret")
    assert encrypted != "secret"
    assert cipher.decrypt(encrypted) == "secret"


def test_token_cipher_rejects_bad_key_and_data() -> None:
    with pytest.raises(OAuthError):
        TokenCipher("bad")
    cipher = TokenCipher(Fernet.generate_key().decode())
    with pytest.raises(OAuthError):
        cipher.decrypt("not-a-token")


def test_authorization_url_and_state(settings_factory, fake_response_class) -> None:
    settings = settings_factory()
    store = EventStore(settings.state_db)
    manager = QBOOAuthManager(settings, store, session=Session([]))
    url = manager.authorization_url()
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert parsed.netloc == "appcenter.intuit.com"
    assert query["client_id"] == ["client-id"]
    assert query["scope"] == ["com.intuit.quickbooks.accounting"]
    manager.validate_state(query["state"][0])
    with pytest.raises(OAuthError):
        manager.validate_state(query["state"][0])


def test_authorization_requires_config(settings_factory) -> None:
    settings = settings_factory(qbo_client_id="")
    manager = QBOOAuthManager(settings, EventStore(settings.state_db))
    with pytest.raises(OAuthError):
        manager.authorization_url()


def test_exchange_code_encrypts_and_stores(settings_factory, fake_response_class) -> None:
    settings = settings_factory()
    store = EventStore(settings.state_db)
    session = Session(
        [
            fake_response_class(
                200,
                {
                    "access_token": "access",
                    "refresh_token": "refresh",
                    "expires_in": 3600,
                    "x_refresh_token_expires_in": 8640000,
                },
            )
        ]
    )
    manager = QBOOAuthManager(settings, store, session=session)
    result = manager.exchange_code("code", "R")
    record = store.get_qbo_token("R")
    assert result["realm_id"] == "R"
    assert record is not None
    assert record["access_token"] != "access"
    assert manager.cipher.decrypt(record["access_token"]) == "access"
    call = session.calls[0]
    assert call[2]["data"]["grant_type"] == "authorization_code"


def test_get_fresh_access_token(settings_factory) -> None:
    settings = settings_factory()
    store = EventStore(settings.state_db)
    manager = QBOOAuthManager(settings, store)
    now = datetime.now(UTC)
    store.upsert_qbo_token(
        {
            "realm_id": "R",
            "environment": "sandbox",
            "access_token": manager.cipher.encrypt("access"),
            "refresh_token": manager.cipher.encrypt("refresh"),
            "access_expires_at": (now + timedelta(hours=1)).isoformat(),
            "refresh_expires_at": None,
            "hard_expires_at": None,
            "updated_at": now.isoformat(),
        }
    )
    assert manager.get_access_token("R") == "access"


def test_refresh_stores_latest_refresh_token(settings_factory, fake_response_class) -> None:
    settings = settings_factory()
    store = EventStore(settings.state_db)
    session = Session(
        [
            fake_response_class(
                200, {"access_token": "new-a", "refresh_token": "new-r", "expires_in": 3600}
            )
        ]
    )
    manager = QBOOAuthManager(settings, store, session=session)
    now = datetime.now(UTC)
    store.upsert_qbo_token(
        {
            "realm_id": "R",
            "environment": "sandbox",
            "access_token": manager.cipher.encrypt("old-a"),
            "refresh_token": manager.cipher.encrypt("old-r"),
            "access_expires_at": (now - timedelta(minutes=1)).isoformat(),
            "refresh_expires_at": None,
            "hard_expires_at": None,
            "updated_at": now.isoformat(),
        }
    )
    assert manager.get_access_token("R") == "new-a"
    record = store.get_qbo_token("R")
    assert record is not None
    assert manager.cipher.decrypt(record["refresh_token"]) == "new-r"


def test_missing_or_wrong_environment_token(settings_factory) -> None:
    settings = settings_factory()
    store = EventStore(settings.state_db)
    manager = QBOOAuthManager(settings, store)
    with pytest.raises(OAuthError, match="not connected"):
        manager.get_access_token("R")
    now = datetime.now(UTC)
    store.upsert_qbo_token(
        {
            "realm_id": "R",
            "environment": "production",
            "access_token": manager.cipher.encrypt("a"),
            "refresh_token": manager.cipher.encrypt("r"),
            "access_expires_at": (now + timedelta(hours=1)).isoformat(),
            "refresh_expires_at": None,
            "hard_expires_at": None,
            "updated_at": now.isoformat(),
        }
    )
    with pytest.raises(OAuthError, match="production"):
        manager.get_access_token("R")


def test_token_http_errors(settings_factory, fake_response_class) -> None:
    settings = settings_factory()
    manager = QBOOAuthManager(
        settings,
        EventStore(settings.state_db),
        session=Session([fake_response_class(400, {"error": "bad"})]),
    )
    with pytest.raises(RemoteAPIError):
        manager.exchange_code("code", "R")


@pytest.mark.parametrize(
    "value,expected",
    [
        ("invoice", "Invoice"),
        ("Sales Receipt", "SalesReceipt"),
        ("purchase_order", "PurchaseOrder"),
    ],
)
def test_canonical_entity(value: str, expected: str) -> None:
    assert canonical_entity_type(value) == expected


def test_canonical_entity_rejects_unknown() -> None:
    with pytest.raises(ValueError):
        canonical_entity_type("Customer")


class OAuthStub:
    def __init__(self):
        self.calls = []

    def get_access_token(self, realm_id, force_refresh=False):
        self.calls.append((realm_id, force_refresh))
        return "new-token" if force_refresh else "token"


def test_qbo_get_entity(settings_factory, fake_response_class) -> None:
    settings = settings_factory()
    session = Session([fake_response_class(200, {"Invoice": {"Id": "1"}})])
    client = QBOClient(settings, OAuthStub(), session=session)
    assert client.get_entity("R", "Invoice", "1") == {"Id": "1"}
    _, args, kwargs = session.calls[0]
    assert args[0] == "GET"
    assert "/v3/company/R/invoice/1" in args[1]
    assert kwargs["params"]["minorversion"] == 75


def test_qbo_401_refresh_and_retry(settings_factory, fake_response_class) -> None:
    oauth = OAuthStub()
    session = Session(
        [fake_response_class(401, {"Fault": {}}), fake_response_class(200, {"Item": {"Id": "1"}})]
    )
    client = QBOClient(settings_factory(), oauth, session=session)
    assert client.get_item("R", "1")["Id"] == "1"
    assert oauth.calls == [("R", False), ("R", True), ("R", False)]


def test_qbo_http_error_contains_tid(settings_factory, fake_response_class) -> None:
    session = Session([fake_response_class(500, {"Fault": {}}, headers={"intuit_tid": "TID"})])
    client = QBOClient(settings_factory(), OAuthStub(), session=session)
    with pytest.raises(RemoteAPIError, match="TID"):
        client.get_item("R", "1")


def test_qbo_missing_entity(settings_factory, fake_response_class) -> None:
    client = QBOClient(
        settings_factory(),
        OAuthStub(),
        session=Session([fake_response_class(200, {"QueryResponse": {}})]),
    )
    with pytest.raises(RemoteAPIError, match="did not contain"):
        client.get_entity("R", "Invoice", "1")


def test_qbo_query_and_cdc(settings_factory, fake_response_class) -> None:
    session = Session(
        [
            fake_response_class(200, {"QueryResponse": {}}),
            fake_response_class(200, {"CDCResponse": []}),
        ]
    )
    client = QBOClient(settings_factory(), OAuthStub(), session=session)
    assert "QueryResponse" in client.query("R", "select * from Invoice")
    assert client.cdc("R", ["Invoice", "Item"], "2026-07-01T00:00:00Z") == {"CDCResponse": []}
    assert session.calls[1][2]["params"]["entities"] == "Invoice,Item"
