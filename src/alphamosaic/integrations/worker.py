"""Safe subprocess supervision for trusted external adapters.

Adapters provide an immutable command and working directory.  Callers provide
only task payloads and cannot turn this layer into a general shell runner.
"""

from __future__ import annotations

import hashlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import IO


class WorkerStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    READY = "READY"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class TrustedWorkerSpec:
    worker_id: str
    executable: str
    fixed_args: tuple[str, ...]
    allowed_root: Path
    working_directory: Path
    environment_keys: tuple[str, ...] = ()
    timeout_seconds: float = 60.0
    max_output_bytes: int = 1_048_576
    resource_limit_seconds: int | None = None

    def __post_init__(self) -> None:
        root = self.allowed_root.resolve()
        workdir = self.working_directory.resolve()
        if not workdir.is_relative_to(root):
            raise ValueError("worker directory is outside the adapter allowlist")
        if not self.executable or Path(self.executable).name != self.executable:
            raise ValueError("worker executable must be a trusted command name")
        if self.timeout_seconds <= 0 or self.max_output_bytes <= 0:
            raise ValueError("worker limits must be positive")

    @property
    def argv_prefix(self) -> tuple[str, ...]:
        # The desktop caller may invoke the wheel via an absolute path while
        # PATH contains a different Python installation or no Python at all.
        executable = sys.executable if self.executable == Path(sys.executable).name else self.executable
        return (executable, *self.fixed_args)


@dataclass
class WorkerRecord:
    task_id: str
    idempotency_key: str
    status: WorkerStatus = WorkerStatus.QUEUED
    submitted_at: float = field(default_factory=time.time)
    started_at: float | None = None
    completed_at: float | None = None
    return_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    diagnostics: list[str] = field(default_factory=list)
    _cancel_requested: bool = field(default=False, repr=False)
    _process: subprocess.Popen[bytes] | None = field(default=None, repr=False)
    _future: Future[None] | None = field(default=None, repr=False)

    def snapshot(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "idempotency_key": self.idempotency_key,
            "status": self.status.value,
            "submitted_at": self.submitted_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "return_code": self.return_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "diagnostics": list(self.diagnostics),
        }


class WorkerSupervisor:
    """Bounded, deduplicating supervisor for adapter-owned workers."""

    def __init__(self, *, max_workers: int = 2, max_tasks: int = 32) -> None:
        if max_workers < 1 or max_tasks < 1:
            raise ValueError("worker limits must be positive")
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="am-worker")
        self._max_tasks = max_tasks
        self._max_retained_tasks = max_tasks * 8
        self._records: dict[str, WorkerRecord] = {}
        self._closed = False
        self._by_key: dict[str, str] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _task_id(idempotency_key: str) -> str:
        return hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _safe_environment(spec: TrustedWorkerSpec) -> dict[str, str]:
        return {
            key: value
            for key in spec.environment_keys
            if (value := os.environ.get(key)) is not None
        }

    def submit(
        self,
        spec: TrustedWorkerSpec,
        *,
        idempotency_key: str,
        input_text: str = "",
    ) -> str:
        with self._lock:
            if self._closed:
                raise RuntimeError("worker supervisor is closed")
            existing = self._by_key.get(idempotency_key)
            if existing is not None:
                return existing
            active = sum(
                record.status in {WorkerStatus.QUEUED, WorkerStatus.RUNNING}
                for record in self._records.values()
            )
            if active >= self._max_tasks:
                raise RuntimeError("worker task quota exceeded")
            task_id = self._task_id(idempotency_key)
            if task_id in self._records:
                return task_id
            record = WorkerRecord(task_id=task_id, idempotency_key=idempotency_key)
            self._prune_records()
            self._records[task_id] = record
            self._by_key[idempotency_key] = task_id
            record._future = self._executor.submit(
                self._run, record, spec, input_text
            )
            return task_id

    def _run(
        self,
        record: WorkerRecord,
        spec: TrustedWorkerSpec,
        input_text: str,
    ) -> None:
        with self._lock:
            if record.status == WorkerStatus.CANCELLED:
                return
            record.status = WorkerStatus.RUNNING
            record.started_at = time.time()
        command = list(spec.argv_prefix)
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        start_new_session = sys.platform != "win32"
        environment = self._safe_environment(spec)
        try:
            process = subprocess.Popen(
                command,
                cwd=spec.working_directory,
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=False,
                shell=False,
                creationflags=creationflags,
                start_new_session=start_new_session,
            )
            with self._lock:
                record._process = process
                cancelled_before_communicate = record._cancel_requested
            if cancelled_before_communicate:
                self._terminate_process(process)
            stdout, stderr, error = self._capture(process, spec, input_text)
            secrets = tuple(
                value for key, value in environment.items()
                if key.endswith(("KEY", "TOKEN", "SECRET")) or (len(value) > 3 and key not in {
                    "TRADINGAGENTS_MODEL", "TRADINGAGENTS_BASE_URL"
                })
            )
            with self._lock:
                record.stdout = self._bounded(self._redact(stdout, secrets), spec.max_output_bytes)
                record.stderr = self._bounded(self._redact(stderr, secrets), spec.max_output_bytes)
                record.return_code = process.returncode
                if record._cancel_requested:
                    record.status = WorkerStatus.CANCELLED
                    record.diagnostics.append("WORKER_CANCELLED")
                elif error:
                    record.status = WorkerStatus.FAILED
                    record.diagnostics.append(error)
                elif process.returncode == 0:
                    record.status = WorkerStatus.READY
                else:
                    record.status = WorkerStatus.FAILED
                    record.diagnostics.append("WORKER_NONZERO_EXIT")
                record.completed_at = time.time()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            with self._lock:
                record.status = WorkerStatus.CANCELLED if record._cancel_requested else WorkerStatus.FAILED
                record.diagnostics.append(f"WORKER_START_FAILED:{type(exc).__name__}")
                record.completed_at = time.time()
        finally:
            with self._lock:
                record._process = None

    def _capture(
        self, process: subprocess.Popen[bytes], spec: TrustedWorkerSpec, payload: str,
    ) -> tuple[str, str, str | None]:
        """Drain both streams concurrently; communicate() buffers everything before truncation."""
        deadline = time.monotonic() + min(spec.timeout_seconds, spec.resource_limit_seconds or spec.timeout_seconds)
        limit = spec.max_output_bytes
        exceeded = threading.Event()
        output, errors = bytearray(), bytearray()

        def drain(stream: IO[bytes], target: bytearray) -> None:
            with stream:
                while chunk := stream.read(min(16384, limit + 1)):
                    space = limit - len(target)
                    target.extend(chunk[:space])
                    if len(chunk) > space:
                        exceeded.set()
                        return

        def send(stream: IO[bytes]) -> None:
            try:
                with stream:
                    stream.write(payload.encode("utf-8"))
            except OSError:
                # A cancelled child may exit before it reads the input.
                return

        assert process.stdin and process.stdout and process.stderr
        threads = (
            threading.Thread(target=drain, args=(process.stdout, output), daemon=True),
            threading.Thread(target=drain, args=(process.stderr, errors), daemon=True),
            threading.Thread(target=send, args=(process.stdin,), daemon=True),
        )
        for thread in threads:
            thread.start()
        failure = None
        while process.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or exceeded.is_set():
                failure = "WORKER_OUTPUT_LIMIT" if exceeded.is_set() else "WORKER_TIMEOUT"
                self._terminate_process(process)
                process.wait(timeout=3)
                break
            try:
                process.wait(timeout=min(0.1, remaining))
            except subprocess.TimeoutExpired:
                continue
        for thread in threads:
            thread.join(timeout=1)
        if any(thread.is_alive() for thread in threads):
            failure = failure or "WORKER_STREAM_TIMEOUT"
        if exceeded.is_set():
            return "", "", "WORKER_OUTPUT_LIMIT"
        def decode(raw: bytearray) -> str:
            return raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")

        return decode(output), decode(errors), failure

    @staticmethod
    def _bounded(value: str, limit: int) -> str:
        encoded = value.encode("utf-8", errors="replace")
        if len(encoded) <= limit:
            return value
        return encoded[:limit].decode("utf-8", errors="replace") + "\n[OUTPUT_TRUNCATED]"

    @staticmethod
    def _redact(value: str, secrets: Sequence[str]) -> str:
        redacted = value
        for secret in secrets:
            if secret:
                redacted = redacted.replace(secret, "[REDACTED]")
        redacted = re.sub(
            r"(?i)([?&](?:token|access_token|api_key|apikey|key|code|secret)=)[^&#\s\\\x22]+",
            r"\1[REDACTED]",
            redacted,
        )
        redacted = re.sub(
            r'(?i)("(?:api[_-]?key|access[_-]?token|oauth[_-]?token|secret|token)"\s*:\s*")[^"]*',
            r"\1[REDACTED]",
            redacted,
        )
        redacted = re.sub(
            r"(?i)(api[_-]?key|access[_-]?token|oauth[_-]?token)(\s*[=:]\s*)([^\s,;&\x22]+)",
            r"\1\2[REDACTED]",
            redacted,
        )
        return re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+", r"\1[REDACTED]", redacted)

    def _prune_records(self) -> None:
        if len(self._records) < self._max_retained_tasks:
            return
        removable = [
            task_id for task_id, record in self._records.items()
            if record.status in {WorkerStatus.READY, WorkerStatus.FAILED, WorkerStatus.CANCELLED}
        ]
        for task_id in removable:
            record = self._records.pop(task_id)
            self._by_key.pop(record.idempotency_key, None)
            if len(self._records) < self._max_retained_tasks:
                break

    @staticmethod
    def _terminate_process(process: subprocess.Popen[bytes]) -> None:
        if sys.platform == "win32":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True, check=False, timeout=3, creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
            if process.poll() is None:
                process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
            # The parent can exit on TERM while descendants remain in the
            # process group, so reap the group after the grace period either way.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            record = self._records.get(task_id)
            if record is None or record.status in {WorkerStatus.READY, WorkerStatus.FAILED, WorkerStatus.CANCELLED}:
                return False
            if record.status == WorkerStatus.QUEUED:
                record._cancel_requested = True
                record.status = WorkerStatus.CANCELLED
                if record._future is not None:
                    record._future.cancel()
                record.completed_at = time.time()
                return True
            process = record._process
            record._cancel_requested = True
        if process is not None:
            self._terminate_process(process)
            return True
        return True

    def status(self, task_id: str) -> dict[str, object]:
        with self._lock:
            record = self._records.get(task_id)
            if record is None:
                return {"status": "UNKNOWN_OR_EXPIRED", "task_id": task_id}
            return record.snapshot()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            task_ids = [
                task_id for task_id, record in self._records.items()
                if record.status in {WorkerStatus.QUEUED, WorkerStatus.RUNNING}
            ]
        for task_id in task_ids:
            self.cancel(task_id)
        self._executor.shutdown(wait=True, cancel_futures=True)

    def __enter__(self) -> WorkerSupervisor:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
