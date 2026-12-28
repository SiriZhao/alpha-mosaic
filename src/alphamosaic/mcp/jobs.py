"""Bounded job execution, in-flight coalescing and durable terminal receipts."""

import json
import re
import sqlite3
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from alphamosaic.core.progress import InterruptedStudy, StudyProgress


class JobManager:
    """Queue local work, retaining the last 128 completed responses across reconnects."""

    def __init__(self, max_jobs: int = 32, max_workers: int = 2, *, home: Path | None = None) -> None:
        if not 1 <= max_workers <= max_jobs <= 128:
            raise ValueError("bounded job/worker limits required")
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="alphamosaic-job")
        self._jobs: dict[str, Future[dict[str, Any]]] = {}
        self._keys: dict[str, str] = {}
        self._progress: dict[str, StudyProgress] = {}
        self._max_jobs = max_jobs
        self._lock = threading.RLock()
        self._closed = False
        self._database = home / "mcp-jobs.sqlite" if home is not None else None

    def submit(self, function: Callable[[], Any], *, key: str | None = None,
               returns_record: bool = False, progress: StudyProgress | None = None) -> str:
        with self._lock:
            if self._closed:
                raise RuntimeError("job manager is closed")
            self._keys = {k: jid for k, jid in self._keys.items() if not self._jobs[jid].done()}
            if key and key in self._keys:
                return self._keys[key]
            if len(self._jobs) >= self._max_jobs:
                expired = next((k for k, job in self._jobs.items() if job.done()), None)
                if expired is None:
                    raise ValueError("local job quota exhausted; wait for an existing job")
                del self._jobs[expired]
                self._progress.pop(expired, None)
            job_id = uuid4().hex
            self._jobs[job_id] = self._executor.submit(self._run, job_id, function, returns_record)
            if progress:
                self._progress[job_id] = progress
            if key:
                self._keys[key] = job_id
            return job_id

    def _run(self, job_id: str, function: Callable[[], Any], returns_record: bool) -> dict[str, Any]:
        try:
            result = function()
            # A successful reconciliation returns the original plan's terminal state.
            # Preserve it inside the record without conflating it with job execution.
            outcome = result.get("status") if isinstance(result, dict) and not returns_record else None
            if outcome in {"FAILED", "CANCELLED", "INVALID_INPUT", "TIMEOUT", "ERROR"}:
                status = "CANCELLED" if outcome == "CANCELLED" else "FAILED"
                state = {"status": status, "job_id": job_id,
                         "diagnostics": result.get("diagnostics") or [str(outcome)]}
            else:
                status = "READY" if outcome in {None, "OK", "READY", "COMPLETED", "SUCCESS"} else "DEGRADED"
                state = {"status": status, "job_id": job_id, "result": result}
        except InterruptedStudy:
            state = {"status": "CANCELLED", "job_id": job_id}
        except Exception as exc:
            state = {"status": "FAILED", "job_id": job_id, "diagnostics": [type(exc).__name__]}
        self._persist(state)
        return state

    def _persist(self, state: dict[str, Any]) -> None:
        if self._database is None:
            return
        try:
            self._database.parent.mkdir(parents=True, exist_ok=True)
            encoded = json.dumps(state, ensure_ascii=False, allow_nan=False)
            with closing(sqlite3.connect(self._database, timeout=3)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS receipts (
                        job_id TEXT PRIMARY KEY, completed_at TEXT NOT NULL, response TEXT NOT NULL)""")
                db.execute("INSERT INTO receipts VALUES (?,?,?)",
                           (state["job_id"], datetime.now(UTC).isoformat(), encoded))
                db.execute("""DELETE FROM receipts WHERE rowid NOT IN
                              (SELECT rowid FROM receipts ORDER BY rowid DESC LIMIT 128)""")
        except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
            # The result is still available to the submitting session.
            state["persistence_error"] = type(exc).__name__

    def _restore(self, job_id: str) -> dict[str, Any] | None:
        if self._database is None or not self._database.is_file() or not re.fullmatch("[a-f0-9]{32}", job_id):
            return None
        try:
            with closing(sqlite3.connect(self._database, timeout=3)) as db:
                row = db.execute("SELECT response FROM receipts WHERE job_id=?", (job_id,)).fetchone()
                return json.loads(row[0]) if row else None
        except (sqlite3.Error, ValueError) as exc:
            return {"job_id": job_id, "status": "FAILED", "diagnostics": [type(exc).__name__]}

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                status = "ALREADY_FINISHED" if self._restore(job_id) else "UNKNOWN_OR_EXPIRED"
            elif job.cancelled():
                status = "CANCELLED"
            elif job.cancel():
                state = {"status": "CANCELLED", "job_id": job_id}
                self._persist(state)
                return state
            elif not job.done() and job_id in self._progress:
                self._progress[job_id].cancel()
                status = "CANCEL_REQUESTED"
            else:
                status = "ALREADY_FINISHED" if job.done() else "RUNNING_USE_DECLARED_WORKER_DEADLINE"
            return {"status": status, "job_id": job_id}

    def status(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return self._restore(job_id) or {"status": "FAILED", "job_id": job_id,
                                               "diagnostics": ["unknown or expired job in this server"]}
        if not job.done():
            wait([job], timeout=0.01)
        if job.cancelled():
            return {"status": "CANCELLED", "job_id": job_id}
        if not job.done():
            monitor = self._progress.get(job_id)
            return {"status": "RUNNING" if job.running() else "QUEUED", "job_id": job_id,
                    **({"progress": monitor.describe()} if monitor and job.running() else {})}
        return job.result()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for job_id, job in self._jobs.items():
                if not job.done() and (not job.running() or job_id in self._progress):
                    self.cancel(job_id)
        self._executor.shutdown(wait=False, cancel_futures=True)
