"""Durable, append-only metadata for external research tasks.

The store records task identity and evidence without retrying an external call
after a process restart.  It is deliberately separate from provider data and
never stores credentials.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

TERMINAL_STATUSES = frozenset(
    {
        "COMPLETED",
        "PARTIAL",
        "FAILED",
        "CANCELLED",
        "TIMEOUT",
        "AUTHORIZATION_REQUIRED",
        "DATA_INSUFFICIENT",
        "UNKNOWN",
        "INTERRUPTED",
    }
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def request_hash(payload: object) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


class IdempotencyConflict(ValueError):
    """The same idempotency key was used for a different request."""


class PersistentTaskStore:
    """SQLite-backed task metadata with immutable request identity."""

    def __init__(self, root: Path, *, framework_id: str) -> None:
        self.root = root.resolve()
        self.framework_id = framework_id
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "tasks.sqlite"
        self._lock = threading.RLock()
        self._initialize()
        self.mark_interrupted()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection, connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS external_tasks (
                    task_id TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    request_hash TEXT NOT NULL,
                    framework_id TEXT NOT NULL,
                    framework_version TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    ended_at TEXT,
                    result_reference TEXT,
                    failure_reason TEXT,
                    config_hash TEXT NOT NULL,
                    worker_pid INTEGER,
                    return_code INTEGER,
                    raw_output_sha256 TEXT,
                    request_json TEXT NOT NULL,
                    result_json TEXT
                );
                CREATE TABLE IF NOT EXISTS external_task_events (
                    task_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    observed_at TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    PRIMARY KEY (task_id, sequence),
                    FOREIGN KEY (task_id) REFERENCES external_tasks(task_id)
                );
                CREATE INDEX IF NOT EXISTS external_tasks_status_idx
                    ON external_tasks(status);
                """
            )

            # Migrate existing stores in place. A lease belongs to one submission,
            # not the client that most recently opened the database to poll it.
            connection.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(external_tasks)")}
            if "owner_id" not in columns:
                connection.execute("ALTER TABLE external_tasks ADD COLUMN owner_id TEXT")
            if "heartbeat" not in columns:
                connection.execute("ALTER TABLE external_tasks ADD COLUMN heartbeat TEXT")

    def mark_interrupted(self) -> None:
        """Fence active rows after a restart without claiming success or failure."""

        with self._lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                UPDATE external_tasks
                SET status = 'INTERRUPTED', ended_at = COALESCE(ended_at, ?),
                    failure_reason = COALESCE(failure_reason, 'service restart before terminal evidence')
                WHERE framework_id = ? AND status IN ('QUEUED', 'RUNNING')
                    AND (owner_id IS NULL OR heartbeat IS NULL OR heartbeat < ?)
                """,
                (_now(), self.framework_id, (datetime.now(UTC) - timedelta(seconds=60)).isoformat()),
            )

    @staticmethod
    def task_id_for(idempotency_key: str) -> str:
        return hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:24]

    def create(
        self,
        *,
        idempotency_key: str,
        request: dict[str, Any],
        framework_version: str | None,
        config_hash: str,
        owner_id: str | None = None,
    ) -> dict[str, Any]:
        digest = request_hash(request)
        task_id = self.task_id_for(idempotency_key)
        with self._lock, closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM external_tasks WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                if existing["request_hash"] != digest:
                    raise IdempotencyConflict(
                        "idempotency key is already bound to a different request"
                    )
                return dict(existing)
            row = {
                "task_id": task_id,
                "idempotency_key": idempotency_key,
                "request_hash": digest,
                "framework_id": self.framework_id,
                "framework_version": framework_version,
                "status": "QUEUED",
                "created_at": _now(),
                "started_at": None,
                "ended_at": None,
                "result_reference": None,
                "failure_reason": None,
                "config_hash": config_hash,
                "worker_pid": None,
                "return_code": None,
                "raw_output_sha256": None,
                "request_json": _canonical(request),
                "result_json": None,
                "owner_id": owner_id,
                "heartbeat": _now() if owner_id else None,
            }
            connection.execute(
                """
                INSERT INTO external_tasks (
                    task_id, idempotency_key, request_hash, framework_id,
                    framework_version, status, created_at, started_at, ended_at,
                    result_reference, failure_reason, config_hash, worker_pid,
                    return_code, raw_output_sha256, request_json, result_json, owner_id, heartbeat
                ) VALUES (
                    :task_id, :idempotency_key, :request_hash, :framework_id,
                    :framework_version, :status, :created_at, :started_at, :ended_at,
                    :result_reference, :failure_reason, :config_hash, :worker_pid,
                    :return_code, :raw_output_sha256, :request_json, :result_json, :owner_id, :heartbeat
                )
                """,
                row,
            )
            return row

    def update(self, task_id: str, **fields: Any) -> dict[str, Any]:
        allowed = {
            "status",
            "started_at",
            "ended_at",
            "result_reference",
            "failure_reason",
            "worker_pid",
            "return_code",
            "raw_output_sha256",
            "result_json",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unsupported task fields: {sorted(unknown)}")
        if not fields:
            return self.get(task_id)
        fields["heartbeat"] = _now()
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = [
            _canonical(value) if name == "result_json" and value is not None else value
            for name, value in fields.items()
        ]
        with self._lock, closing(self._connect()) as connection, connection:
            connection.execute(
                f"""UPDATE external_tasks SET {assignments} WHERE task_id = ?
                    AND status IN ('QUEUED', 'RUNNING')""",
                (*values, task_id),
            )
        return self.get(task_id)

    def append_event(self, task_id: str, sequence: int, event: dict[str, Any]) -> None:
        self.append_events(task_id, ((sequence, event),))

    def append_events(self, task_id: str, events: Iterable[tuple[int, dict[str, Any]]]) -> None:
        with self._lock, closing(self._connect()) as connection, connection:
            connection.executemany(
                """
                INSERT OR IGNORE INTO external_task_events
                    (task_id, sequence, observed_at, event_json)
                VALUES (?, ?, ?, ?)
                """,
                ((task_id, seq, _now(), _canonical(event)) for seq, event in events),
            )

    def event_count(self, task_id: str) -> int:
        with self._lock, closing(self._connect()) as connection:
            row = connection.execute("SELECT count(*) FROM external_task_events WHERE task_id=?", (task_id,)).fetchone()
            return int(row[0])

    def events(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock, closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT event_json FROM external_task_events WHERE task_id = ? ORDER BY sequence",
                (task_id,),
            ).fetchall()
        return [json.loads(row["event_json"]) for row in rows]

    def get(self, task_id: str) -> dict[str, Any]:
        with self._lock, closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT * FROM external_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        if row is None:
            return {"task_id": task_id, "status": "UNKNOWN_OR_EXPIRED"}
        if row["status"] in {"QUEUED", "RUNNING"} and row["owner_id"] and (
            row["heartbeat"] is None or row["heartbeat"] < (datetime.now(UTC) - timedelta(seconds=60)).isoformat()
        ):
            self.mark_interrupted()
            return self.get(task_id)
        result = dict(row)
        result["request"] = json.loads(result.pop("request_json"))
        encoded = result.pop("result_json")
        result["result"] = json.loads(encoded) if encoded else None
        return result

    def list(self, *, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._lock, closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT task_id FROM external_tasks WHERE framework_id = ? ORDER BY created_at DESC LIMIT ?",
                (self.framework_id, limit),
            ).fetchall()
        return [self.get(row["task_id"]) for row in rows]
