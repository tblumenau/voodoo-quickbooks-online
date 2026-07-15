from __future__ import annotations

from voodoo_quickbooks_online.item_map import ItemLocationMap
from voodoo_quickbooks_online.rules import RuleSet
from voodoo_quickbooks_online.state import EventStore, QBOJob
from voodoo_quickbooks_online.transactions import TransactionMapper
from voodoo_quickbooks_online.worker import QBOBackgroundWorker, QBOJobProcessor


class QBO:
    def __init__(self, entity=None, error=None):
        self.entity = entity
        self.error = error
        self.calls = []

    def get_entity(self, realm, entity_type, entity_id):
        self.calls.append((realm, entity_type, entity_id))
        if self.error:
            raise self.error
        return self.entity


def _processor(
    settings, store, qbo, repo_root, execute=lambda mapped, key: {"mode": mapped["mode"]}
):
    rules = RuleSet(repo_root / "config/qbo_rules.yaml")
    mapper = TransactionMapper(rules, ItemLocationMap(repo_root / "config/item_locations.csv"))
    return QBOJobProcessor(settings, store, qbo, rules, mapper, execute)


def _job(**overrides):
    values = dict(
        id=1,
        event_key="E",
        realm_id="R",
        entity_type="Invoice",
        entity_id="239",
        operation="Create",
        event_time=None,
        payload={},
        attempts=1,
    )
    values.update(overrides)
    return QBOJob(**values)


def test_process_job_maps_invoice(settings_factory, repo_root, invoice, tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    processor = _processor(settings_factory(state_db=store.path), store, QBO(invoice), repo_root)
    result = processor.process_job(_job())
    assert result["results"][0]["mode"] == "direct"


def test_process_job_ignores_unknown_entity(settings_factory, repo_root, tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    qbo = QBO({})
    processor = _processor(settings_factory(state_db=store.path), store, qbo, repo_root)
    result = processor.process_job(_job(entity_type="Customer"))
    assert result["ignored"]
    assert qbo.calls == []


def test_process_job_ignores_no_rule(settings_factory, repo_root, tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    qbo = QBO({})
    processor = _processor(settings_factory(state_db=store.path), store, qbo, repo_root)
    result = processor.process_job(_job(operation="Update"))
    assert result["ignored"]
    assert qbo.calls == []


def test_process_job_realm_allowlist(settings_factory, repo_root, tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    qbo = QBO({})
    processor = _processor(
        settings_factory(state_db=store.path, qbo_allowed_realms=("OTHER",)),
        store,
        qbo,
        repo_root,
    )
    assert processor.process_job(_job())["ignored"]
    assert qbo.calls == []


def test_process_one_success(settings_factory, repo_root, invoice, tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    store.enqueue_qbo_job(
        event_key="E",
        realm_id="R",
        entity_type="Invoice",
        entity_id="239",
        operation="Create",
        event_time=None,
        payload={},
    )
    processor = _processor(settings_factory(state_db=store.path), store, QBO(invoice), repo_root)
    assert processor.process_one()
    assert store.recent_qbo_jobs()[0]["status"] == "succeeded"
    assert not processor.process_one()


def test_process_one_retries_failure(settings_factory, repo_root, tmp_path) -> None:
    store = EventStore(tmp_path / "state.sqlite3")
    store.enqueue_qbo_job(
        event_key="E",
        realm_id="R",
        entity_type="Invoice",
        entity_id="239",
        operation="Create",
        event_time=None,
        payload={},
    )
    processor = _processor(
        settings_factory(state_db=store.path, qbo_worker_retry_base_seconds=1),
        store,
        QBO(error=RuntimeError("boom")),
        repo_root,
    )
    assert processor.process_one()
    assert store.recent_qbo_jobs()[0]["status"] == "retry"


def test_background_worker_start_stop() -> None:
    class Processor:
        def __init__(self):
            self.calls = 0

        def process_one(self):
            self.calls += 1
            return False

    processor = Processor()
    worker = QBOBackgroundWorker(processor, 0.01)
    worker.start()
    worker.start()
    worker.stop()
    assert processor.calls >= 1
