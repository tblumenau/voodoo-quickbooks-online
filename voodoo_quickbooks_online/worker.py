"""Process queued QBO changes outside Intuit's webhook acknowledgement path.

Intuit expects a webhook receiver to answer quickly.  The route therefore
verifies and stores each change, while this worker performs the slower QBO read,
rule evaluation, mapping, and Voodoo action.  Separating those phases also gives
transient failures a visible, bounded retry policy.

The included worker is a single daemon thread suitable for this approachable
one-process example.  Larger deployments can retain :class:`QBOJobProcessor`
and replace the polling/thread boundary with their job system of choice.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from .config import Settings
from .qbo_client import QBOClient, canonical_entity_type
from .rules import RuleSet
from .state import EventStore, QBOJob
from .transactions import TransactionMapper

logger = logging.getLogger(__name__)


class QBOJobProcessor:
    """Turn one durable QBO job into zero or more mapped Voodoo actions."""

    def __init__(
        self,
        settings: Settings,
        store: EventStore,
        qbo: QBOClient,
        rules: RuleSet,
        mapper: TransactionMapper,
        execute_mapped: Callable[[dict[str, Any], str], dict[str, Any]],
    ) -> None:
        """Store the service boundaries needed for one complete job lifecycle.

        ``execute_mapped`` is injected from the app so the worker reuses the same
        normalized validation and Voodoo execution helpers. Direct-command
        execution has per-command child idempotency claims. Unlike a manual
        entity request, a worker job is not wrapped by the app's outer event
        claim; Order and Order-action retries therefore rely on the durable job
        state and have the partial-failure limitation documented in the guides.
        """

        self.settings = settings
        self.store = store
        self.qbo = qbo
        self.rules = rules
        self.mapper = mapper
        self.execute_mapped = execute_mapped

    def _potential_rules(self, job: QBOJob) -> list[Any]:
        """Find cheap entity/operation candidates before making a QBO API call.

        Status and custom-field conditions require the complete entity and are
        evaluated later.  This first filter avoids needless network requests for
        unsupported entities or operations with no enabled rule.
        """

        try:
            canonical = canonical_entity_type(job.entity_type)
        except ValueError:
            return []
        return [
            rule
            for rule in self.rules.rules
            if rule.enabled
            and rule.entity == canonical
            and (job.operation.title() in rule.operations or "Any" in rule.operations)
        ]

    def process_job(self, job: QBOJob) -> dict[str, Any]:
        """Fetch, select, map, and execute one claimed QBO change.

        Realm allowlisting is checked before any remote read.  No applicable
        rule is a successful ignored result, not a failure.  Multiple matching
        rules intentionally produce multiple results.
        """

        allowed = set(self.settings.qbo_allowed_realms)
        if allowed and job.realm_id not in allowed:
            return {"ignored": True, "reason": "realm is not in QBO_ALLOWED_REALMS"}

        potential = self._potential_rules(job)
        if not potential:
            return {
                "ignored": True,
                "reason": "no enabled rule for entity and operation",
                "entity_type": job.entity_type,
                "operation": job.operation,
            }

        # Deleted and voided transactions may no longer be readable from QBO.
        # A cleanup-only rule needs just the stable entity ID to derive the same
        # Voodoo order number, so a tiny synthetic entity avoids an impossible
        # read while still allowing abort/delete actions.
        cleanup_only = all(rule.action == "order_actions" for rule in potential)
        if cleanup_only and job.operation.title() in {"Delete", "Void"}:
            entity = {"Id": job.entity_id, "SyncToken": "0"}
        else:
            entity = self.qbo.get_entity(job.realm_id, job.entity_type, job.entity_id)

        rules = self.rules.matching(job.entity_type, job.operation, entity)
        if not rules:
            return {"ignored": True, "reason": "rule conditions did not match"}

        results = []
        for rule in rules:
            mapped = self.mapper.map_rule(
                rule,
                realm_id=job.realm_id,
                entity_type=canonical_entity_type(job.entity_type),
                entity=entity,
                operation=job.operation,
                event_id=job.event_key,
            )
            if mapped.get("mode") == "ignored":
                results.append(mapped)
                continue
            result = self.execute_mapped(mapped, job.event_key)
            result["rule"] = rule.name
            results.append(result)
        return {
            "realm_id": job.realm_id,
            "entity_type": job.entity_type,
            "entity_id": job.entity_id,
            "operation": job.operation,
            "results": results,
        }

    def process_one(self) -> bool:
        """Claim and finish at most one due job, returning whether one was found.

        Failures use exponential backoff based on the current attempt, capped at
        one hour.  Once ``QBO_WORKER_MAX_ATTEMPTS`` is reached the row remains a
        visible terminal failure for operator review/CDC or manual recovery.
        """

        job = self.store.claim_next_qbo_job()
        if job is None:
            return False
        try:
            result = self.process_job(job)
            self.store.mark_qbo_job_success(job.id, result)
            logger.info(
                "Processed QBO job %s: %s %s/%s",
                job.event_key,
                job.operation,
                job.entity_type,
                job.entity_id,
            )
        except Exception as exc:
            retry = job.attempts < self.settings.qbo_worker_max_attempts
            # 10, 20, 40... seconds by default prevents a failing dependency
            # from being hammered, while the cap keeps recovery reasonably prompt.
            delay = min(
                self.settings.qbo_worker_retry_base_seconds * (2 ** max(0, job.attempts - 1)),
                3600,
            )
            self.store.mark_qbo_job_failure(
                job.id,
                str(exc),
                retry=retry,
                delay_seconds=delay if retry else 0,
            )
            if retry:
                logger.warning(
                    "QBO job %s failed on attempt %s; retrying in %ss: %s",
                    job.event_key,
                    job.attempts,
                    delay,
                    exc,
                )
            else:
                logger.exception("QBO job %s failed permanently", job.event_key)
        return True


class QBOBackgroundWorker:
    """Poll the local queue on one lifecycle-managed daemon thread."""

    def __init__(self, processor: QBOJobProcessor, poll_seconds: float):
        """Store the processor and idle wait interval without starting work yet."""

        self.processor = processor
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start one worker thread; repeated starts while alive are harmless."""

        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="qbo-webhook-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Ask the worker to stop and wait briefly for an orderly exit."""

        self._stop.set()
        if self._thread:
            self._thread.join(timeout=max(2.0, self.poll_seconds * 4))

    def _run(self) -> None:
        """Process continuously, using the stop event as an interruptible idle wait."""

        while not self._stop.is_set():
            processed = self.processor.process_one()
            if not processed:
                self._stop.wait(self.poll_seconds)
