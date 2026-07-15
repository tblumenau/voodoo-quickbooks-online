from __future__ import annotations

from datetime import UTC, datetime

import pytest

from voodoo_quickbooks_online.state import (
    EventStore,
    IdempotencyConflict,
    make_event_key,
    payload_hash,
)


def test_hash_and_event_key_are_stable() -> None:
    assert payload_hash({"b": 2, "a": 1}) == payload_hash({"a": 1, "b": 2})
    assert make_event_key("x", " id ", {}) == "x:id"
    assert make_event_key("x", None, {}).startswith("x:sha256:")


def test_claim_success_and_replay(tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    claim = store.claim(direction="out", event_key="1", kind="test", payload={"a": 1})
    assert claim.is_new
    assert (
        store.claim(direction="out", event_key="1", kind="test", payload={"a": 1}).state
        == "processing"
    )
    store.mark_success(direction="out", event_key="1", result={"ok": True})
    replay = store.claim(direction="out", event_key="1", kind="test", payload={"a": 1})
    assert replay.state == "succeeded"
    assert replay.result == {"ok": True}
    assert store.recent()[0]["status"] == "succeeded"


def test_claim_conflict(tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    store.claim(direction="out", event_key="1", kind="test", payload={"a": 1})
    with pytest.raises(IdempotencyConflict):
        store.claim(direction="out", event_key="1", kind="test", payload={"a": 2})


def test_failed_claim_can_retry(tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    store.claim(direction="out", event_key="1", kind="test", payload={})
    store.mark_failure(direction="out", event_key="1", error="boom")
    assert store.claim(direction="out", event_key="1", kind="test", payload={}).is_new


def test_oauth_state_single_use(tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    store.create_oauth_state("abc", 600)
    assert store.consume_oauth_state("abc")
    assert not store.consume_oauth_state("abc")
    assert not store.consume_oauth_state("missing")


def test_token_crud(tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    record = {
        "realm_id": "R",
        "environment": "sandbox",
        "access_token": "enc-a",
        "refresh_token": "enc-r",
        "access_expires_at": datetime.now(UTC).isoformat(),
        "refresh_expires_at": None,
        "hard_expires_at": None,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    store.upsert_qbo_token(record)
    assert store.get_qbo_token("R")["access_token"] == "enc-a"
    assert store.list_qbo_connections()[0]["realm_id"] == "R"
    assert "access_token" not in store.list_qbo_connections()[0]
    assert store.delete_qbo_token("R")
    assert store.get_qbo_token("R") is None


def test_job_queue_success(tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    inserted = store.enqueue_qbo_job(
        event_key="E",
        realm_id="R",
        entity_type="Invoice",
        entity_id="1",
        operation="Create",
        event_time=None,
        payload={"x": 1},
    )
    assert inserted
    assert not store.enqueue_qbo_job(
        event_key="E",
        realm_id="R",
        entity_type="Invoice",
        entity_id="1",
        operation="Create",
        event_time=None,
        payload={"x": 1},
    )
    job = store.claim_next_qbo_job()
    assert job is not None and job.attempts == 1
    store.mark_qbo_job_success(job.id, {"ok": True})
    assert store.claim_next_qbo_job() is None
    recent = store.recent_qbo_jobs()
    assert recent[0]["status"] == "succeeded"
    assert recent[0]["result"] == {"ok": True}


def test_job_queue_retry_and_terminal_failure(tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    store.enqueue_qbo_job(
        event_key="E",
        realm_id="R",
        entity_type="Invoice",
        entity_id="1",
        operation="Create",
        event_time=None,
        payload={},
    )
    job = store.claim_next_qbo_job()
    assert job is not None
    store.mark_qbo_job_failure(job.id, "retry", retry=True, delay_seconds=0)
    retry = store.claim_next_qbo_job()
    assert retry is not None and retry.attempts == 2
    store.mark_qbo_job_failure(retry.id, "done", retry=False, delay_seconds=0)
    assert store.claim_next_qbo_job() is None
    assert store.recent_qbo_jobs()[0]["status"] == "failed"
