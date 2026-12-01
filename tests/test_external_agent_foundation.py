"""UNIT_TEST and FIXTURE_INTEGRATION coverage for external agent infrastructure."""

from __future__ import annotations

import json
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from alphamosaic.integrations.external_contracts import (
    AdapterObservation,
    AdapterOperation,
    ExternalAgentAdapter,
    ExternalTaskRequest,
    FrameworkMetadata,
    IntegrationMaturity,
)
from alphamosaic.integrations.external_registry import ExternalAdapterRegistry
from alphamosaic.integrations.orchestration import ResearchOrchestrator
from alphamosaic.integrations.transport import NDJSONTransport
from alphamosaic.integrations.worker import (
    TrustedWorkerSpec,
    WorkerStatus,
    WorkerSupervisor,
)
from alphamosaic.reporting.external_evidence import (
    EvidenceIssue,
    EvidenceReference,
    EvidenceSourceClass,
    ResearchEvidenceRecord,
    ValidationStatus,
    merge_evidence,
)

NOW = datetime.now(UTC)


class FakeAdapter:
    def __init__(self, framework_id: str, claim: str = "BULLISH") -> None:
        self.metadata = FrameworkMetadata(
            framework_id=framework_id,
            framework_name=framework_id,
            framework_version="fixture-1",
            framework_type="fixture",
            adapter_version="test-1",
            runtime="FIXTURE",
            supported_capabilities=("RESEARCH",),
            supported_platforms=("WINDOWS",),
            license="FIXTURE_ONLY",
            authentication_requirements=(),
            data_requirements=("FIXTURE_DATA",),
            configuration_status="CONFIGURED",
            availability_status="AVAILABLE",
        )
        self.claim = claim

    def discover(self) -> AdapterObservation:
        return AdapterObservation(
            AdapterOperation.DISCOVER,
            "READY",
            (IntegrationMaturity.ADAPTER_PRESENT, IntegrationMaturity.INSTALLED),
        )

    def submit_task(self, request: ExternalTaskRequest) -> AdapterObservation:
        return AdapterObservation(
            AdapterOperation.SUBMIT_TASK,
            "READY",
            (IntegrationMaturity.CALLED,),
            details={"framework_id": self.metadata.framework_id, "claim": self.claim},
        )

    def inspect(self) -> AdapterObservation:
        return AdapterObservation(AdapterOperation.INSPECT, "READY")

    def install_status(self) -> AdapterObservation:
        return AdapterObservation(AdapterOperation.INSTALL_STATUS, "READY")

    def authentication_status(self) -> AdapterObservation:
        return AdapterObservation(AdapterOperation.AUTHENTICATION_STATUS, "READY")

    def validate_configuration(self) -> AdapterObservation:
        return AdapterObservation(AdapterOperation.VALIDATE_CONFIGURATION, "READY")

    def get_task_status(self, task_id: str) -> AdapterObservation:
        return AdapterObservation(AdapterOperation.GET_TASK_STATUS, "READY", details={"task_id": task_id})

    def get_task_result(self, task_id: str) -> AdapterObservation:
        return AdapterObservation(AdapterOperation.GET_TASK_RESULT, "READY", details={"task_id": task_id})

    def cancel_task(self, task_id: str) -> AdapterObservation:
        return AdapterObservation(AdapterOperation.CANCEL_TASK, "READY", details={"task_id": task_id})

    def health_check(self) -> AdapterObservation:
        return AdapterObservation(AdapterOperation.HEALTH_CHECK, "READY")


def python_spec(tmp_path: Path, code: str, *, timeout: float = 2) -> TrustedWorkerSpec:
    return TrustedWorkerSpec(
        worker_id="fixture-worker",
        executable=Path(sys.executable).name,
        fixed_args=("-c", code),
        allowed_root=tmp_path,
        working_directory=tmp_path,
        environment_keys=("PATH",),
        timeout_seconds=timeout,
    )


def wait_for(supervisor: WorkerSupervisor, task_id: str, status: WorkerStatus) -> dict[str, object]:
    deadline = time.time() + 8
    while time.time() < deadline:
        snapshot = supervisor.status(task_id)
        if snapshot["status"] == status.value:
            return snapshot
        time.sleep(0.01)
    return supervisor.status(task_id)


def test_adapter_contract_and_registry_keep_maturity_explicit() -> None:
    adapter = FakeAdapter("fixture.one")
    registry = ExternalAdapterRegistry()
    registry.register(adapter)
    assert registry.get("fixture.one") is adapter
    assert registry.discover_all()[0].maturity == (
        IntegrationMaturity.ADAPTER_PRESENT,
        IntegrationMaturity.INSTALLED,
    )
    with pytest.raises(ValueError, match="already registered"):
        registry.register(adapter)


def test_worker_fixture_success_separates_stdout_stderr_and_deduplicates(tmp_path: Path) -> None:
    code = (
        "import sys; print('out'); print('diagnostic', file=sys.stderr); "
        "data=sys.stdin.read(); print(data)"
    )
    with WorkerSupervisor(max_workers=1) as supervisor:
        spec = python_spec(tmp_path, code)
        first = supervisor.submit(spec, idempotency_key="same", input_text="payload")
        second = supervisor.submit(spec, idempotency_key="same", input_text="ignored")
        assert first == second
        result = wait_for(supervisor, first, WorkerStatus.READY)
        assert "out" in str(result["stdout"])
        assert "payload" in str(result["stdout"])
        assert result["stderr"] == "diagnostic\n"
        assert result["return_code"] == 0


def test_worker_nonzero_exit_is_failed(tmp_path: Path) -> None:
    with WorkerSupervisor() as supervisor:
        task_id = supervisor.submit(
            python_spec(tmp_path, "import sys; print('bad', file=sys.stderr); sys.exit(3)"),
            idempotency_key="nonzero",
        )
        result = wait_for(supervisor, task_id, WorkerStatus.FAILED)
        assert result["return_code"] == 3
        assert "WORKER_NONZERO_EXIT" in cast(list[str], result["diagnostics"])


def test_worker_redacts_allowlisted_secrets_and_auth_patterns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AM_FIXTURE_TOKEN", "secret-value")
    code = (
        "import os,sys; print(os.environ['AM_FIXTURE_TOKEN']); "
        "print('api_key=inline-secret Bearer inline-bearer', file=sys.stderr)"
    )
    spec = TrustedWorkerSpec(
        worker_id="redaction-fixture",
        executable=Path(sys.executable).name,
        fixed_args=("-c", code),
        allowed_root=tmp_path,
        working_directory=tmp_path,
        environment_keys=("PATH", "AM_FIXTURE_TOKEN"),
    )
    with WorkerSupervisor() as supervisor:
        task_id = supervisor.submit(spec, idempotency_key="redaction")
        result = wait_for(supervisor, task_id, WorkerStatus.READY)
        combined = f"{result['stdout']} {result['stderr']}"
        assert "secret-value" not in combined
        assert "inline-secret" not in combined
        assert "inline-bearer" not in combined
        assert "[REDACTED]" in combined


def test_worker_timeout_and_cancel_are_not_success(tmp_path: Path) -> None:
    with WorkerSupervisor(max_workers=1) as supervisor:
        timeout_id = supervisor.submit(
            python_spec(tmp_path, "import time; time.sleep(5)", timeout=0.1),
            idempotency_key="timeout",
        )
        timeout = wait_for(supervisor, timeout_id, WorkerStatus.FAILED)
        assert "WORKER_TIMEOUT" in cast(list[str], timeout["diagnostics"])
        cancel_id = supervisor.submit(
            python_spec(tmp_path, "import time; time.sleep(5)"),
            idempotency_key="cancel",
        )
        deadline = time.time() + 3
        while supervisor.status(cancel_id)["status"] != WorkerStatus.RUNNING.value and time.time() < deadline:
            time.sleep(0.01)
        assert supervisor.cancel(cancel_id)
        cancelled = wait_for(supervisor, cancel_id, WorkerStatus.CANCELLED)
        assert cancelled["status"] == WorkerStatus.CANCELLED.value


def test_worker_start_failure_does_not_stick_in_running(tmp_path: Path) -> None:
    spec = TrustedWorkerSpec(
        worker_id="missing",
        executable="definitely-not-a-command",
        fixed_args=(),
        allowed_root=tmp_path,
        working_directory=tmp_path,
        environment_keys=("PATH",),
    )
    with WorkerSupervisor() as supervisor:
        task_id = supervisor.submit(spec, idempotency_key="start-failure")
        result = wait_for(supervisor, task_id, WorkerStatus.FAILED)
        assert result["status"] == WorkerStatus.FAILED.value
        assert result["started_at"] is not None


def test_worker_quota_blocks_second_active_task(tmp_path: Path) -> None:
    started = threading.Event()
    code = "import time; time.sleep(0.3)"
    with WorkerSupervisor(max_workers=1, max_tasks=1) as supervisor:
        first = supervisor.submit(python_spec(tmp_path, code), idempotency_key="first")
        while supervisor.status(first)["status"] == WorkerStatus.QUEUED.value:
            time.sleep(0.01)
        with pytest.raises(RuntimeError, match="quota"):
            supervisor.submit(python_spec(tmp_path, code), idempotency_key="second")
        assert wait_for(supervisor, first, WorkerStatus.READY)["status"] == WorkerStatus.READY.value
    assert not started.is_set()


def test_ndjson_handles_chunks_final_line_unknown_and_invalid_json() -> None:
    transport = NDJSONTransport(max_event_bytes=512)
    first = json.dumps({"event_type": "known", "payload": {"x": 1}}) + "\n"
    second = json.dumps({"type": "future", "payload": {"x": 2}})
    assert transport.feed(first[:7]) == ()
    assert len(transport.feed(first[7:])) == 1
    assert transport.feed(second) == ()
    events = transport.close(stream="stdout")
    assert len(events) == 1
    assert events[0].event_type == "future"
    assert transport.raw_records[events[0].raw_reference] == second
    assert transport.feed("not-json\n", stream="stdout") == ()
    assert transport.feed("log on stderr\n", stream="stderr") == ()
    assert {item.kind for item in transport.diagnostics} == {"INVALID_JSON", "STDERR_OUTPUT"}


def test_ndjson_rejects_oversized_event_and_preserves_sequence() -> None:
    transport = NDJSONTransport(max_event_bytes=4)
    assert transport.feed('{"x":1}\n') == ()
    assert transport.diagnostics[0].kind == "EVENT_TOO_LARGE"
    assert transport.diagnostics[0].sequence == 1


def test_ndjson_marks_malformed_unterminated_final_event() -> None:
    transport = NDJSONTransport()
    assert transport.feed('{"event_type":') == ()
    assert transport.close() == ()
    assert transport.diagnostics[0].kind == "INCOMPLETE_EVENT"


def evidence(adapter: ExternalAgentAdapter, result: object) -> ResearchEvidenceRecord:
    typed_result = cast(AdapterObservation, result)
    value = str(typed_result.details["claim"])
    return ResearchEvidenceRecord(
        research_run_id="run-1",
        framework_id=adapter.metadata.framework_id,
        framework_version=adapter.metadata.framework_version,
        adapter_version=adapter.metadata.adapter_version,
        execution_timestamp=NOW,
        completion_timestamp=NOW,
        model_provider=None,
        model_identifier=None,
        data_providers=("FIXTURE",),
        data_as_of=NOW,
        input_snapshot_hash="fixture-input",
        configuration_hash="fixture-config",
        raw_output_reference=f"fixture:{adapter.metadata.framework_id}",
        source_references=(
            EvidenceReference(
                reference_id=f"src-{adapter.metadata.framework_id}",
                source_class=EvidenceSourceClass.COMPUTED_RESULT,
                locator="fixture://result",
            ),
        ),
        validation_status=ValidationStatus.PARTIAL,
        claims=(f"direction={value}",),
    )


def test_evidence_associates_multiple_sources_and_retains_conflict() -> None:
    one, two = FakeAdapter("one"), FakeAdapter("two", "BEARISH")
    one_result = one.submit_task(ExternalTaskRequest("one", "research", {}, "one"))
    two_result = two.submit_task(ExternalTaskRequest("two", "research", {}, "two"))
    result = merge_evidence((evidence(one, one_result), evidence(two, two_result)))
    assert len(result.records) == 2
    assert result.validation_status == ValidationStatus.CONFLICTED
    assert result.conflicts[0].framework_ids == ("one", "two")


def test_evidence_records_explicit_missing_stale_and_reproducibility_issues() -> None:
    record = ResearchEvidenceRecord(
        research_run_id="run-issues",
        framework_id="fixture",
        framework_version=None,
        adapter_version="test",
        execution_timestamp=NOW,
        completion_timestamp=NOW,
        model_provider=None,
        model_identifier=None,
        data_providers=(),
        data_as_of=None,
        input_snapshot_hash=None,
        configuration_hash=None,
        raw_output_reference=None,
        validation_status=ValidationStatus.PARTIAL,
        issues=(
            EvidenceIssue.CITATION_MISSING,
            EvidenceIssue.DATA_TIME_MISMATCH,
            EvidenceIssue.COMPUTATION_NOT_REPRODUCIBLE,
        ),
    )
    assert EvidenceIssue.CITATION_MISSING in record.issues
    assert EvidenceIssue.DATA_TIME_MISMATCH in record.issues


def test_orchestrator_keeps_each_framework_result_and_conflict() -> None:
    adapters = (FakeAdapter("one"), FakeAdapter("two", "BEARISH"))
    request = ExternalTaskRequest("req-1", "research", {"symbol": "AAA"}, "req-1")
    outcome = ResearchOrchestrator(adapters).run(request, evidence_builder=evidence)
    assert len(outcome.adapter_results) == 2
    assert outcome.evidence.validation_status == ValidationStatus.CONFLICTED
