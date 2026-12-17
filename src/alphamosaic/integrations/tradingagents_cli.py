"""TradingAgents v1.0.3 CLI adapter with durable task and evidence handling."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from alphamosaic import __version__
from alphamosaic.integrations.external_contracts import (
    AdapterObservation,
    AdapterOperation,
    ExternalTaskRequest,
    FrameworkMetadata,
    IntegrationMaturity,
)
from alphamosaic.integrations.task_store import (
    TERMINAL_STATUSES,
    IdempotencyConflict,
    PersistentTaskStore,
    request_hash,
)
from alphamosaic.integrations.tradingagents_cli_worker import (
    PROVIDER_KEYS,
    WORKER_ENV,
    cli_prefix,
    local_cli,
)
from alphamosaic.integrations.tradingagents_events import (
    SUPPORTED_FRAMEWORK_VERSION,
    TradingAgentsEventParser,
)
from alphamosaic.integrations.worker import TrustedWorkerSpec, WorkerStatus, WorkerSupervisor

ADAPTER_VERSION = __version__
DEFAULT_DISTRIBUTION = "Ubuntu-24.04"
SUPPORTED_CAPABILITIES = (
    "FUNDAMENTAL",
    "TECHNICAL",
    "NEWS",
    "SENTIMENT",
    "DEBATE",
    "RISK",
    "SOURCES",
)
_AUTH_KEYS = PROVIDER_KEYS


def _iso_epoch(value: object) -> str | None:
    if not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(value, UTC).isoformat()


class TradingAgentsCLIAdapter:
    """Trusted adapter for a fixed official CLI invocation.

    The caller can provide a research prompt and idempotency key only.  The
    executable, runtime mode, distribution, output limits and environment are
    selected by this adapter.
    """

    metadata = FrameworkMetadata(
        framework_id="tradingagents",
        framework_name="TradingAgents",
        framework_version=SUPPORTED_FRAMEWORK_VERSION,
        framework_type="agentic_research_cli",
        adapter_version=ADAPTER_VERSION,
        runtime="Node CLI via native Linux/macOS or WSL2",
        supported_capabilities=SUPPORTED_CAPABILITIES,
        supported_platforms=("linux", "darwin", "wsl2", "windows-host"),
        license="Apache-2.0",
        authentication_requirements=("ChatGPT OAuth or provider key",),
        data_requirements=("configured TradingAgents data route and license terms",),
        configuration_status="DISCOVERABLE",
        availability_status="UNKNOWN_UNTIL_INSPECTED",
    )

    def __init__(
        self,
        home: Path,
        *,
        runtime: str | None = None,
        distribution: str = DEFAULT_DISTRIBUTION,
        max_workers: int = 1,
        timeout_seconds: float = 900,
    ) -> None:
        if runtime not in {None, "native", "wsl2"}:
            raise ValueError("runtime must be native, wsl2, or omitted for discovery")
        if distribution != DEFAULT_DISTRIBUTION:
            raise ValueError("only the audited Ubuntu-24.04 distribution is supported")
        if not 1 <= max_workers <= 4:
            raise ValueError("max_workers must be between 1 and 4")
        if not 30 <= timeout_seconds <= 3600:
            raise ValueError("timeout_seconds must be between 30 and 3600")
        self.home = home.resolve()
        self.runtime_root = self.home / "tradingagents"
        self.runtime_root.mkdir(parents=True, exist_ok=True)
        self.runtime = runtime
        self.distribution = distribution
        self.timeout_seconds = timeout_seconds
        self._workers = WorkerSupervisor(max_workers=max_workers, max_tasks=32)
        self._store = PersistentTaskStore(self.runtime_root / "tasks", framework_id="tradingagents")
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.RLock()
        self._probe_cache: tuple[float, AdapterObservation] | None = None

    def _runtime(self) -> str | None:
        if self.runtime:
            return self.runtime
        if platform.system().lower() in {"linux", "darwin"} and (local_cli() or shutil.which("tradingagents")):
            return "native"
        if shutil.which("wsl.exe") or shutil.which("wsl"):
            return "wsl2"
        return None

    def _probe_command(self, runtime: str) -> list[str]:
        return [*cli_prefix(runtime, self.distribution), "--version"]

    def _probe(self) -> tuple[str | None, str | None, list[str]]:
        runtime = self._runtime()
        if runtime is None:
            return None, None, ["official CLI and audited WSL2 launcher were not found"]
        try:
            completed = subprocess.run(
                self._probe_command(runtime),
                cwd=self.runtime_root,
                env={key: value for key in ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TRADINGAGENTS_HOME") if (value := os.environ.get(key)) is not None},
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                shell=False,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return runtime, None, [f"CLI probe failed: {type(exc).__name__}"]
        output = (completed.stdout or "").strip().splitlines()
        version_text = output[0].strip() if output else None
        diagnostics = [] if completed.returncode == 0 else [f"CLI probe exited {completed.returncode}"]
        if completed.stderr:
            diagnostics.append("CLI probe emitted stderr")
        return runtime, version_text if completed.returncode == 0 else None, diagnostics

    @staticmethod
    def _maturity(*states: IntegrationMaturity) -> tuple[IntegrationMaturity, ...]:
        return tuple(dict.fromkeys(states))

    def discover(self) -> AdapterObservation:
        runtime = self._runtime()
        details = {
            "runtime": runtime,
            "host_platform": platform.platform(aliased=True),
            "native_cli_found": bool(shutil.which("tradingagents")),
            "local_cli_found": bool(local_cli()),
            "wsl_launcher_found": bool(shutil.which("wsl.exe") or shutil.which("wsl")),
            "distribution": self.distribution,
            "official_version": SUPPORTED_FRAMEWORK_VERSION,
        }
        return AdapterObservation(
            operation=AdapterOperation.DISCOVER,
            status="READY" if runtime else "NOT_INSTALLED",
            maturity=self._maturity(IntegrationMaturity.ADAPTER_PRESENT),
            details=details,
            diagnostics=() if runtime else ("no supported CLI runtime discovered",),
        )

    def inspect(self) -> AdapterObservation:
        with self._lock:
            if self._probe_cache and self._probe_cache[0] > time.monotonic():
                return self._probe_cache[1]
            observation = self._inspect_runtime()
            self._probe_cache = (time.monotonic() + 10, observation)
            return observation

    def _inspect_runtime(self) -> AdapterObservation:
        runtime, version_text, diagnostics = self._probe()
        version_ok = version_text in {SUPPORTED_FRAMEWORK_VERSION, f"v{SUPPORTED_FRAMEWORK_VERSION}"}
        maturity = [IntegrationMaturity.ADAPTER_PRESENT]
        if runtime and version_ok:
            maturity.append(IntegrationMaturity.INSTALLED)
        return AdapterObservation(
            operation=AdapterOperation.INSPECT,
            status="READY" if version_ok else "UNAVAILABLE" if runtime else "NOT_INSTALLED",
            maturity=self._maturity(*maturity),
            details={"runtime": runtime, "reported_version": version_text, "expected_version": SUPPORTED_FRAMEWORK_VERSION},
            diagnostics=tuple(diagnostics) if diagnostics else (() if version_ok else ("unsupported CLI version",)),
        )

    def install_status(self) -> AdapterObservation:
        inspected = self.inspect()
        return AdapterObservation(
            operation=AdapterOperation.INSTALL_STATUS,
            status="INSTALLED" if IntegrationMaturity.INSTALLED in inspected.maturity else inspected.status,
            maturity=inspected.maturity,
            details=inspected.details,
            diagnostics=inspected.diagnostics,
        )

    def authentication_status(self) -> AdapterObservation:
        configured = tuple(key for key in _AUTH_KEYS if key in os.environ and bool(os.environ[key]))
        local_server = bool(os.environ.get("TRADINGAGENTS_BASE_URL") and os.environ.get("TRADINGAGENTS_MODEL"))
        diagnostics = (
            "provider settings detected; authentication has not been tested"
            if configured or local_server
            else "no provider key present; ChatGPT OAuth status is not inspected"
        )
        maturity = self._maturity(IntegrationMaturity.ADAPTER_PRESENT)

        return AdapterObservation(
            operation=AdapterOperation.AUTHENTICATION_STATUS,
            status="CONFIGURED" if configured or local_server else "NOT_CONFIGURED",
            maturity=maturity,
            details={"configured_key_names": list(configured), "custom_model_server": local_server, "chatgpt_oauth": "NOT_INSPECTED"},
            diagnostics=(diagnostics,),
        )

    def validate_configuration(self) -> AdapterObservation:
        installed = self.inspect()
        auth = self.authentication_status()
        ready = IntegrationMaturity.INSTALLED in installed.maturity and auth.status == "CONFIGURED"
        maturity = self._maturity(*installed.maturity)
        if ready:
            maturity += (IntegrationMaturity.CONFIGURED,)
        return AdapterObservation(
            operation=AdapterOperation.VALIDATE_CONFIGURATION,
            status="CONFIGURED" if ready else "BLOCKED",
            maturity=maturity,
            details={"install": installed.details, "authentication": auth.details, "data_route": "NOT_VALIDATED"},
            diagnostics=installed.diagnostics + ("authentication or data route still requires explicit acceptance",),
        )

    def _spec(self) -> TrustedWorkerSpec:
        return TrustedWorkerSpec(
            worker_id="tradingagents-cli-v1.0.3",
            executable=Path(sys.executable).name,
            fixed_args=("-I", "-m", "alphamosaic.integrations.tradingagents_cli_worker"),
            allowed_root=self.home,
            working_directory=self.runtime_root,
            environment_keys=WORKER_ENV,
            timeout_seconds=self.timeout_seconds,
            max_output_bytes=4 * 1024 * 1024,
            resource_limit_seconds=int(self.timeout_seconds),
        )

    @staticmethod
    def _config_hash(request: ExternalTaskRequest, runtime: str) -> str:
        return request_hash({"capability": request.capability, "runtime": runtime, "distribution": DEFAULT_DISTRIBUTION})

    def submit_task(self, request: ExternalTaskRequest) -> AdapterObservation:
        if request.capability != "research":
            return AdapterObservation(
                operation=AdapterOperation.SUBMIT_TASK,
                status="UNSUPPORTED",
                diagnostics=("only the bounded research capability is supported",),
            )
        if not isinstance(request.idempotency_key, str) or not 1 <= len(request.idempotency_key) <= 256:
            return AdapterObservation(
                operation=AdapterOperation.SUBMIT_TASK,
                status="INVALID_INPUT",
                diagnostics=("idempotency_key must be a bounded non-empty string",),
            )
        prompt = request.payload.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt.strip()) > 4000:
            return AdapterObservation(
                operation=AdapterOperation.SUBMIT_TASK,
                status="INVALID_INPUT",
                diagnostics=("payload.prompt must be a bounded non-empty string",),
            )
        runtime = self._runtime()
        if runtime is None:
            return AdapterObservation(
                operation=AdapterOperation.SUBMIT_TASK,
                status="NOT_INSTALLED",
                diagnostics=("no supported TradingAgents runtime discovered; no call made",),
            )
        inspected = self.inspect()
        if inspected.status != "READY":
            return AdapterObservation(
                operation=AdapterOperation.SUBMIT_TASK,
                status="BLOCKED",
                details={"runtime": runtime, "install": inspected.details},
                diagnostics=inspected.diagnostics + ("official CLI version/runtime was not validated; no call made",),
            )
        owner_id = uuid4().hex
        body = {"prompt": prompt.strip(), "runtime": runtime, "distribution": self.distribution,
                "timeout_seconds": int(self.timeout_seconds)}
        config_hash = self._config_hash(request, runtime)
        try:
            row = self._store.create(
                idempotency_key=request.idempotency_key,
                request={**body, "prompt": request_hash(body["prompt"])},
                owner_id=owner_id,
                framework_version=SUPPORTED_FRAMEWORK_VERSION,
                config_hash=config_hash,
            )
        except IdempotencyConflict as exc:
            return AdapterObservation(
                operation=AdapterOperation.SUBMIT_TASK,
                status="IDEMPOTENCY_CONFLICT",
                diagnostics=(str(exc),),
            )
        task_id = str(row["task_id"])
        if row.get("owner_id") != owner_id:
            return AdapterObservation(
                operation=AdapterOperation.SUBMIT_TASK,
                status="EXISTING_TASK",
                maturity=self._maturity(IntegrationMaturity.ADAPTER_PRESENT),
                details={"task_id": task_id, "task": self._public_task(row)},
                diagnostics=("idempotency key resolves to an existing task; no external retry",),
            )
        with self._lock:
            try:
                self._workers.submit(
                    self._spec(),
                    idempotency_key=request.idempotency_key,
                    input_text=json.dumps(body),
                )
            except (OSError, RuntimeError, ValueError) as exc:
                self._store.update(
                    task_id,
                    status="FAILED",
                    ended_at=datetime.now(UTC).isoformat(),
                    failure_reason=f"worker submission failed: {type(exc).__name__}",
                )
                return AdapterObservation(
                    operation=AdapterOperation.SUBMIT_TASK,
                    status="FAILED",
                    details={"task_id": task_id},
                    diagnostics=(f"worker submission failed: {type(exc).__name__}",),
                )
            thread = threading.Thread(target=self._monitor, args=(task_id,), daemon=False)
            self._threads[task_id] = thread
            thread.start()
        return AdapterObservation(
            operation=AdapterOperation.SUBMIT_TASK,
            status="ACCEPTED",
            maturity=self._maturity(IntegrationMaturity.ADAPTER_PRESENT),
            details={"task_id": task_id, "request_hash": row["request_hash"], "config_hash": config_hash, "runtime": runtime},
        )

    @staticmethod
    def _public_task(row: dict[str, Any]) -> dict[str, Any]:
        return {
            key: row.get(key)
            for key in (
                "task_id",
                "framework_id",
                "framework_version",
                "status",
                "created_at",
                "started_at",
                "ended_at",
                "result_reference",
                "failure_reason",
                "config_hash",
                "worker_pid",
                "return_code",
                "raw_output_sha256",
            )
        }

    def _monitor(self, task_id: str) -> None:
        try:
            last_status = None
            next_heartbeat = 0.0
            while True:
                snapshot = self._workers.status(task_id)
                status = snapshot.get("status")
                if status in {WorkerStatus.QUEUED.value, WorkerStatus.RUNNING.value}:
                    started = _iso_epoch(snapshot.get("started_at"))
                    fields: dict[str, Any] = {"status": status}
                    if started:
                        fields["started_at"] = started
                    if last_status != status or time.monotonic() >= next_heartbeat:
                        self._store.update(task_id, **fields)
                        last_status = status
                        next_heartbeat = time.monotonic() + 5
                    time.sleep(0.1)
                    continue
                stdout = str(snapshot.get("stdout", ""))
                stderr = str(snapshot.get("stderr", ""))
                parser = TradingAgentsEventParser()
                parser.feed(stdout)
                parser.feed(stderr, stream="stderr")
                parser.close_all()
                return_code = snapshot.get("return_code")
                exit_code = return_code if isinstance(return_code, int) else None
                result = parser.result(exit_code=exit_code)
                worker_diagnostics = snapshot.get("diagnostics")
                diagnostics = worker_diagnostics if isinstance(worker_diagnostics, list) else []
                if "WORKER_TIMEOUT" in diagnostics:
                    result_status = "TIMEOUT"
                elif "WORKER_OUTPUT_LIMIT" in diagnostics or "WORKER_STREAM_TIMEOUT" in diagnostics:
                    result_status = "FAILED"
                elif status == WorkerStatus.CANCELLED.value:
                    result_status = "CANCELLED"
                elif status == WorkerStatus.FAILED.value and result.status == "UNKNOWN":
                    result_status = "FAILED"
                else:
                    result_status = result.status
                result_dict = result.as_dict()
                result_dict["status"] = result_status
                result_dict["data_quality"] = "MODEL_INFERENCE" if result.answer else "MISSING"
                result_dict["source_coverage"] = (
                    "INCOMPLETE" if result.missing_citations else "CITED" if result.sources else "NO_SOURCES"
                )
                result_dict["observation_authority"] = False
                result_dict["worker_status"] = status
                result_dict["diagnostics"] = [*diagnostics, *result.diagnostics]
                raw_hash = hashlib.sha256((stdout + "\n" + stderr).encode("utf-8")).hexdigest()
                result_dict["raw_output_sha256"] = raw_hash
                output_dir = self.runtime_root / "tasks" / task_id
                output_dir.mkdir(parents=True, exist_ok=True)
                stdout_path = output_dir / "stdout.ndjson"
                stderr_path = output_dir / "stderr.log"
                result_path = output_dir / "result.json"
                for path, content in ((stdout_path, stdout), (stderr_path, stderr), (result_path, json.dumps(result_dict, sort_keys=True, indent=2))):
                    if not path.exists():
                        path.write_text(content, encoding="utf-8")
                self._store.append_events(task_id, (
                    (event.sequence, {
                        "v": event.version, "seq": event.sequence, "ts": event.timestamp.isoformat(),
                        "event": event.event, "raw_reference": event.raw_reference,
                    })
                    for event in result.events
                ))
                end = _iso_epoch(snapshot.get("completed_at")) or datetime.now(UTC).isoformat()
                self._store.update(
                    task_id,
                    status=result_status,
                    started_at=_iso_epoch(snapshot.get("started_at")),
                    ended_at=end,
                    result_reference=str(result_path.relative_to(self.home)),
                    failure_reason="; ".join(result_dict["diagnostics"][:8]) or None,
                    worker_pid=None,
                    return_code=snapshot.get("return_code"),
                    raw_output_sha256=raw_hash,
                    result_json=result_dict,
                )
                return
        except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
            self._workers.cancel(task_id)
            self._store.update(task_id, status="FAILED", ended_at=datetime.now(UTC).isoformat(),
                               failure_reason=f"task evidence storage failed: {type(exc).__name__}")
        finally:
            with self._lock:
                self._threads.pop(task_id, None)

    def get_task_status(self, task_id: str) -> AdapterObservation:
        row = self._store.get(task_id)
        status = str(row.get("status", "UNKNOWN_OR_EXPIRED"))
        maturity = [IntegrationMaturity.ADAPTER_PRESENT]
        if status in {"COMPLETED", "PARTIAL"}:
            maturity.append(IntegrationMaturity.CALLED)
        return AdapterObservation(
            operation=AdapterOperation.GET_TASK_STATUS,
            status=status,
            maturity=self._maturity(*maturity),
            details={"task": self._public_task(row), "events": self._store.event_count(task_id)},
            diagnostics=(str(row.get("failure_reason")),) if row.get("failure_reason") else (),
        )

    def get_task_result(self, task_id: str) -> AdapterObservation:
        row = self._store.get(task_id)
        if row.get("status") == "UNKNOWN_OR_EXPIRED":
            return AdapterObservation(operation=AdapterOperation.GET_TASK_RESULT, status="UNKNOWN_OR_EXPIRED", details=row)
        status = str(row.get("status"))
        result = row.get("result")
        if status not in TERMINAL_STATUSES or result is None:
            return AdapterObservation(
                operation=AdapterOperation.GET_TASK_RESULT,
                status=status,
                details={"task": self._public_task(row)},
                diagnostics=("result is not terminal or was not durably written",),
            )
        return AdapterObservation(
            operation=AdapterOperation.GET_TASK_RESULT,
            status=status,
            maturity=self.get_task_status(task_id).maturity,
            details={"task": self._public_task(row), "result": result, "events": self._store.events(task_id)},
            diagnostics=tuple(result.get("diagnostics", [])) if isinstance(result, dict) else (),
        )

    def cancel_task(self, task_id: str) -> AdapterObservation:
        row = self._store.get(task_id)
        if row.get("status") == "UNKNOWN_OR_EXPIRED":
            return AdapterObservation(operation=AdapterOperation.CANCEL_TASK, status="UNKNOWN_OR_EXPIRED", details=row)
        with self._lock:
            cancelled = self._workers.cancel(task_id)
        if cancelled:
            self._store.update(task_id, status="CANCELLED", ended_at=datetime.now(UTC).isoformat(), failure_reason="user cancellation requested")
            return AdapterObservation(operation=AdapterOperation.CANCEL_TASK, status="CANCELLED", details={"task": self._public_task(self._store.get(task_id))})
        return AdapterObservation(
            operation=AdapterOperation.CANCEL_TASK,
            status="CANNOT_CANCEL_AFTER_RESTART" if row.get("status") == "INTERRUPTED" else str(row.get("status")),
            details={"task": self._public_task(row)},
            diagnostics=("the original worker is no longer owned by this process; task was not retried",),
        )

    def health_check(self) -> AdapterObservation:
        install = self.inspect()
        auth = self.authentication_status()
        last = self._store.list(limit=1)
        latest = self._public_task(last[0]) if last else None
        completed = bool(latest and latest["status"] == "COMPLETED" and
                         latest["framework_version"] == SUPPORTED_FRAMEWORK_VERSION)
        status = "READY" if install.status == "READY" and completed else "DEGRADED"
        maturity = self._maturity(*install.maturity, *auth.maturity)
        return AdapterObservation(
            operation=AdapterOperation.HEALTH_CHECK,
            status=status,
            maturity=maturity,
            details={"install": install.details, "authentication": auth.details, "last_task": latest, "data_service": "NOT_VALIDATED"},
            diagnostics=install.diagnostics + auth.diagnostics,
        )

    def list_tasks(self, *, limit: int = 100) -> list[dict[str, Any]]:
        return [self._public_task(row) for row in self._store.list(limit=limit)]

    def close(self) -> None:
        self._workers.close()
        with self._lock:
            monitors = list(self._threads.values())
        for thread in monitors:
            thread.join(timeout=3)
