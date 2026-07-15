"""Remember events, OAuth connections, and webhook jobs in local SQLite.

Backend integrations must assume that networks retry.  This store gives each
logical event a stable identity, records whether its side effect completed, and
replays a prior result instead of repeating a light/order action.  It also holds
single-use OAuth state, encrypted token strings, and a small webhook work queue.

SQLite keeps this example easy to run as one process with no external database.
The class boundary is intentionally narrow enough to replace with PostgreSQL or
a message broker when a deployment needs multiple processes or higher
availability.  Completed audit/job rows are retained; production operators
should add a volume- and compliance-appropriate export/retention policy.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""

    return datetime.now(UTC)


def utc_now_iso() -> str:
    """Return an unambiguous UTC timestamp suitable for SQLite and JSON."""

    return utc_now().isoformat()


def canonical_json(value: Any) -> str:
    """Serialize equivalent JSON-like values in one deterministic form."""

    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def payload_hash(value: Any) -> str:
    """Return a stable SHA-256 fingerprint of JSON-like content."""

    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def make_event_key(kind: str, explicit_id: str | None, payload: Any) -> str:
    """Build the duplicate-detection key for one logical event.

    A caller-supplied ID is easiest to trace and therefore wins.  Without one,
    a content hash makes byte/order-equivalent JSON requests reproducible.  The
    event ``kind`` namespaces unrelated workflows that happen to share an ID.
    """

    if explicit_id and explicit_id.strip():
        return f"{kind}:{explicit_id.strip()}"
    return f"{kind}:sha256:{payload_hash(payload)}"


class IdempotencyConflict(ValueError):
    """One idempotency key was reused for different content (HTTP 409)."""


@dataclass(slots=True)
class ClaimResult:
    """Tell a caller to execute, wait, or replay an event.

    ``state`` is ``new``, ``processing``, or ``succeeded``.  A succeeded claim
    carries the result that a duplicate request should receive.
    """

    state: str
    result: Any | None = None
    error: str | None = None

    @property
    def is_new(self) -> bool:
        """Return whether this caller owns and should execute the event."""

        return self.state == "new"


@dataclass(slots=True)
class QBOJob:
    """One claimed QBO change ready for background processing.

    ``attempts`` includes the current claim and controls the worker's retry
    policy.  ``payload`` is the original normalized webhook record for audit;
    the worker normally fetches the authoritative current QBO entity.
    """

    id: int
    event_key: str
    realm_id: str
    entity_type: str
    entity_id: str
    operation: str
    event_time: str | None
    payload: dict[str, Any]
    attempts: int


class EventStore:
    """A transaction-safe local ledger and single-process webhook queue.

    Each operation opens a short-lived connection, commits on success, and
    closes promptly.  The processing timeout applies to generic idempotency
    claims.  It does **not** currently reclaim a QBO job stranded in
    ``processing`` by a process crash; such a row needs operator recovery or a
    CDC/manual replay.  This limitation matters when evaluating production
    durability and should not be confused with persistent enqueue storage.
    """

    def __init__(self, path: str | Path, *, processing_timeout_seconds: int = 300):
        """Create/open the database and configure stale generic-claim recovery."""

        self.path = Path(path)
        self.processing_timeout = timedelta(seconds=processing_timeout_seconds)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        """Create one configured SQLite connection for a single operation."""

        conn = sqlite3.connect(self.path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        # WAL lets readers overlap the single SQLite writer.  The busy timeout
        # waits for short competing writes instead of immediately raising
        # ``database is locked``.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection that commits/rolls back and always closes."""

        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _initialize(self) -> None:
        """Create all tables/indexes on first use without disturbing existing rows.

        ``events`` is the idempotency/audit ledger, ``oauth_states`` stores raw
        one-time CSRF values until callback, ``qbo_tokens`` stores token strings
        already encrypted by the OAuth manager, and ``qbo_jobs`` is the worker
        queue.
        """

        with self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    direction TEXT NOT NULL,
                    event_key TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    result_json TEXT,
                    error TEXT,
                    received_at TEXT NOT NULL,
                    completed_at TEXT,
                    UNIQUE(direction, event_key)
                );
                CREATE INDEX IF NOT EXISTS idx_events_received_at
                    ON events(received_at DESC);

                CREATE TABLE IF NOT EXISTS oauth_states (
                    state TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS qbo_tokens (
                    realm_id TEXT PRIMARY KEY,
                    environment TEXT NOT NULL,
                    access_token TEXT NOT NULL,
                    refresh_token TEXT NOT NULL,
                    access_expires_at TEXT NOT NULL,
                    refresh_expires_at TEXT,
                    hard_expires_at TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS qbo_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_key TEXT NOT NULL UNIQUE,
                    realm_id TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    event_time TEXT,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TEXT NOT NULL,
                    error TEXT,
                    result_json TEXT,
                    received_at TEXT NOT NULL,
                    completed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_qbo_jobs_pending
                    ON qbo_jobs(status, next_attempt_at, id);
                """
            )

    # ------------------------------------------------------------------
    # Generic idempotency/audit events
    # ------------------------------------------------------------------
    def claim(
        self,
        *,
        direction: str,
        event_key: str,
        kind: str,
        payload: Any,
    ) -> ClaimResult:
        """Atomically claim an event or report a prior attempt's state.

        The same key with different canonical content is a conflict rather than
        an unsafe guess.  A completed event returns its stored result.  A recent
        in-progress event tells the caller not to run concurrently.  Failed or
        stale generic claims can be taken again, allowing deliberate retries.
        """

        payload_json = canonical_json(payload)
        now = utc_now_iso()
        with self._connection() as conn:
            # BEGIN IMMEDIATE serializes the claim decision.  Without its write
            # lock, two requests could both decide that one stale/failed event is
            # available and repeat the physical side effect concurrently.
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO events
                    (direction, event_key, kind, status, payload_json, received_at)
                VALUES (?, ?, ?, 'processing', ?, ?)
                """,
                (direction, event_key, kind, payload_json, now),
            )
            if cur.rowcount == 1:
                return ClaimResult("new")

            row = conn.execute(
                """
                SELECT status, payload_json, result_json, error, received_at
                FROM events WHERE direction = ? AND event_key = ?
                """,
                (direction, event_key),
            ).fetchone()
            if row is None:
                raise RuntimeError("event claim disappeared unexpectedly")
            if row["payload_json"] != payload_json:
                raise IdempotencyConflict(
                    f"idempotency key {event_key!r} was already used for a different payload"
                )
            if row["status"] == "succeeded":
                result = json.loads(row["result_json"]) if row["result_json"] else None
                return ClaimResult("succeeded", result=result)
            if row["status"] == "processing":
                try:
                    received_at = datetime.fromisoformat(row["received_at"])
                    stale = utc_now() - received_at >= self.processing_timeout
                except (TypeError, ValueError):
                    stale = True
                if not stale:
                    return ClaimResult("processing")

            # A failed claim, or a generic processing claim older than the
            # configured timeout, becomes owned by this new attempt.
            conn.execute(
                """
                UPDATE events SET status='processing', error=NULL, result_json=NULL,
                    received_at=?, completed_at=NULL
                WHERE direction=? AND event_key=?
                """,
                (now, direction, event_key),
            )
            return ClaimResult("new")

    def mark_success(self, *, direction: str, event_key: str, result: Any) -> None:
        """Record the completed result that future duplicate requests replay."""

        with self._connection() as conn:
            conn.execute(
                """
                UPDATE events SET status='succeeded', result_json=?, error=NULL,
                    completed_at=? WHERE direction=? AND event_key=?
                """,
                (canonical_json(result), utc_now_iso(), direction, event_key),
            )

    def mark_failure(self, *, direction: str, event_key: str, error: str) -> None:
        """Record a failed attempt so a later delivery may claim it again."""

        with self._connection() as conn:
            conn.execute(
                """
                UPDATE events SET status='failed', error=?, completed_at=?
                WHERE direction=? AND event_key=?
                """,
                (error[:4000], utc_now_iso(), direction, event_key),
            )

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent ledger rows with stored JSON decoded for operators."""

        limit = max(1, min(limit, 1000))
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT direction, event_key, kind, status, payload_json,
                       result_json, error, received_at, completed_at
                FROM events ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json"))
            raw_result = item.pop("result_json")
            item["result"] = json.loads(raw_result) if raw_result else None
            result.append(item)
        return result

    # ------------------------------------------------------------------
    # OAuth CSRF states and encrypted token records
    # ------------------------------------------------------------------
    def create_oauth_state(self, state: str, ttl_seconds: int) -> None:
        """Store one raw, random OAuth state until its expiry time.

        Expired rows are pruned opportunistically.  The value is intentionally
        single-use but is not hashed in this implementation, so protect the
        SQLite file with the same care as other connection state.
        """

        now = utc_now()
        expires = now + timedelta(seconds=ttl_seconds)
        with self._connection() as conn:
            conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now.isoformat(),))
            conn.execute(
                "INSERT OR REPLACE INTO oauth_states(state, created_at, expires_at) VALUES(?,?,?)",
                (state, now.isoformat(), expires.isoformat()),
            )

    def consume_oauth_state(self, state: str) -> bool:
        """Delete a state on first lookup and report whether it was still valid."""

        now = utc_now_iso()
        with self._connection() as conn:
            # Selection and deletion share one write transaction.  Two callback
            # requests therefore cannot both consume the same browser state.
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT expires_at FROM oauth_states WHERE state=?", (state,)
            ).fetchone()
            conn.execute("DELETE FROM oauth_states WHERE state=?", (state,))
            return bool(row and row["expires_at"] >= now)

    def upsert_qbo_token(self, record: dict[str, Any]) -> None:
        """Insert or replace one company's already-encrypted OAuth token record.

        SQLite ``ON CONFLICT`` updates the complete pair in one transaction, so
        an Intuit refresh-token rotation cannot leave mismatched token values.
        """

        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO qbo_tokens(
                    realm_id, environment, access_token, refresh_token,
                    access_expires_at, refresh_expires_at, hard_expires_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(realm_id) DO UPDATE SET
                    environment=excluded.environment,
                    access_token=excluded.access_token,
                    refresh_token=excluded.refresh_token,
                    access_expires_at=excluded.access_expires_at,
                    refresh_expires_at=excluded.refresh_expires_at,
                    hard_expires_at=excluded.hard_expires_at,
                    updated_at=excluded.updated_at
                """,
                (
                    record["realm_id"],
                    record["environment"],
                    record["access_token"],
                    record["refresh_token"],
                    record["access_expires_at"],
                    record.get("refresh_expires_at"),
                    record.get("hard_expires_at"),
                    record.get("updated_at", utc_now_iso()),
                ),
            )

    def get_qbo_token(self, realm_id: str) -> dict[str, Any] | None:
        """Return one company's encrypted token record, or ``None`` if absent."""

        with self._connection() as conn:
            row = conn.execute("SELECT * FROM qbo_tokens WHERE realm_id=?", (realm_id,)).fetchone()
        return dict(row) if row else None

    def list_qbo_connections(self) -> list[dict[str, Any]]:
        """List safe connection/expiry metadata without encrypted token columns."""

        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT realm_id, environment, access_expires_at, refresh_expires_at,
                       hard_expires_at, updated_at
                FROM qbo_tokens ORDER BY realm_id
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_qbo_token(self, realm_id: str) -> bool:
        """Delete local tokens and report whether a record existed.

        This removes local connection material only; it does not revoke consent
        in Intuit's application-management interface.
        """

        with self._connection() as conn:
            cur = conn.execute("DELETE FROM qbo_tokens WHERE realm_id=?", (realm_id,))
        return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Durable QBO webhook work queue
    # ------------------------------------------------------------------
    def enqueue_qbo_job(
        self,
        *,
        event_key: str,
        realm_id: str,
        entity_type: str,
        entity_id: str,
        operation: str,
        event_time: str | None,
        payload: dict[str, Any],
    ) -> bool:
        """Persist one webhook change and return whether it was newly inserted.

        The unique event key turns Intuit redelivery into a harmless duplicate.
        Enqueueing commits before the webhook route acknowledges HTTP 200, so a
        pending job survives an ordinary restart.
        """

        now = utc_now_iso()
        with self._connection() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO qbo_jobs(
                    event_key, realm_id, entity_type, entity_id, operation,
                    event_time, payload_json, status, next_attempt_at, received_at
                ) VALUES(?,?,?,?,?,?,?,'pending',?,?)
                """,
                (
                    event_key,
                    realm_id,
                    entity_type,
                    entity_id,
                    operation,
                    event_time,
                    canonical_json(payload),
                    now,
                    now,
                ),
            )
        return cur.rowcount == 1

    def claim_next_qbo_job(self) -> QBOJob | None:
        """Atomically move the next due pending/retry job to ``processing``.

        Ordering by numeric ID gives stable first-in processing among due jobs.
        The attempt count is incremented with the claim.  This query deliberately
        selects only ``pending`` and ``retry``; there is no stale-processing
        recovery for QBO jobs yet, so a crash after this update can strand one.
        """

        now = utc_now_iso()
        with self._connection() as conn:
            # One immediate write transaction prevents two worker threads or
            # manual process-one requests from claiming the same queued row.
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT * FROM qbo_jobs
                WHERE status IN ('pending','retry') AND next_attempt_at <= ?
                ORDER BY id LIMIT 1
                """,
                (now,),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE qbo_jobs SET status='processing', attempts=attempts+1 WHERE id=?",
                (row["id"],),
            )
        return QBOJob(
            id=row["id"],
            event_key=row["event_key"],
            realm_id=row["realm_id"],
            entity_type=row["entity_type"],
            entity_id=row["entity_id"],
            operation=row["operation"],
            event_time=row["event_time"],
            payload=json.loads(row["payload_json"]),
            attempts=row["attempts"] + 1,
        )

    def mark_qbo_job_success(self, job_id: int, result: Any) -> None:
        """Finish a claimed job and retain its normalized result for inspection."""

        with self._connection() as conn:
            conn.execute(
                """
                UPDATE qbo_jobs SET status='succeeded', result_json=?, error=NULL,
                    completed_at=? WHERE id=?
                """,
                (canonical_json(result), utc_now_iso(), job_id),
            )

    def mark_qbo_job_failure(
        self,
        job_id: int,
        error: str,
        *,
        retry: bool,
        delay_seconds: int = 0,
    ) -> None:
        """Schedule a retry or mark a job terminally failed.

        The worker calculates backoff and decides whether attempts remain; this
        persistence method simply records that decision and next due time.
        Error text is bounded to keep a surprising remote response from growing
        the database row without limit.
        """

        next_attempt = (utc_now() + timedelta(seconds=delay_seconds)).isoformat()
        status = "retry" if retry else "failed"
        completed = None if retry else utc_now_iso()
        with self._connection() as conn:
            conn.execute(
                """
                UPDATE qbo_jobs SET status=?, error=?, next_attempt_at=?, completed_at=?
                WHERE id=?
                """,
                (status, error[:4000], next_attempt, completed, job_id),
            )

    def recent_qbo_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent queue status/results as decoded operator-friendly rows."""

        limit = max(1, min(limit, 1000))
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT id, event_key, realm_id, entity_type, entity_id, operation,
                       event_time, status, attempts, next_attempt_at, error,
                       result_json, received_at, completed_at
                FROM qbo_jobs ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            raw_result = item.pop("result_json")
            item["result"] = json.loads(raw_result) if raw_result else None
            result.append(item)
        return result
