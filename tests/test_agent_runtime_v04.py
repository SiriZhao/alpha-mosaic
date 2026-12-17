"""Synthetic contract tests for research and job boundaries. No external calls."""

import asyncio
import json
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_danelfin_lifecycle import install_lifecycle_doubles
from test_external_agent_foundation import wait_for
from test_integrations import signal
from test_opportunity_pipeline import FixtureProvider
from test_tradingagents_cli import envelope

from alphamosaic.core.contracts import DataBatch, DataQuality, SignalDirection, Status
from alphamosaic.integrations.danelfin import DanelfinAdapter
from alphamosaic.integrations.external_contracts import IntegrationMaturity
from alphamosaic.integrations.task_store import PersistentTaskStore
from alphamosaic.integrations.tradingagents_cli import TradingAgentsCLIAdapter
from alphamosaic.integrations.tradingagents_cli_worker import _command
from alphamosaic.integrations.tradingagents_events import TradingAgentsEventParser
from alphamosaic.integrations.worker import TrustedWorkerSpec, WorkerStatus, WorkerSupervisor
from alphamosaic.mcp.jobs import JobManager
from alphamosaic.research_engine import ResearchEngine
from alphamosaic.signals_fusion import SignalFusionEngine


def test_fast_reuses_batches_without_network_or_model_and_rejects_wrong_identity(tmp_path, monkeypatch):
    provider = FixtureProvider()
    engine = ResearchEngine(provider, tmp_path)
    batches = {s: provider.history(s, None, None) for s in ("AAA", "BBB", "SPY")}
    batches["CCC"] = batches["AAA"]
    batches["DDD"] = DataBatch(evidence=[], status=Status.NETWORK_ERROR)

    def fail(*args, **kwargs):
        raise AssertionError("a frozen FAST run cannot call an external service")

    monkeypatch.setattr(provider, "history", fail)
    monkeypatch.setattr(engine.danelfin, "score_sync", fail)
    monkeypatch.setattr(engine.tradingagents, "research", fail)
    monkeypatch.setattr(engine.sec, "fundamentals", fail)
    up, down, wrong, empty, missing = engine.research(
        ["AAA", "BBB", "CCC", "DDD", "EEE"], batches=batches, cutoff=provider.now
    )
    assert up.fused_signal.direction == SignalDirection.BULLISH
    assert down.fused_signal.direction == SignalDirection.BEARISH
    assert down.outcomes[0].metadata["relative_strength_spy_63d"] is not None
    assert down.outcomes[0].metadata["quality"] == "FIXTURE"
    assert up.entry_reference_price is None and up.fused_signal.research_confidence is None
    assert "REQUESTED_SYMBOL_MISMATCH" in wrong.candidate_reason
    for item in wrong, empty, missing:
        assert item.fused_signal.direction == SignalDirection.INSUFFICIENT_EVIDENCE
        assert item.entry_reference_price is None
        assert item.action == "OBSERVE"
        assert item.outcomes[0].status != Status.OK


def test_research_preserves_neutral_vs_future_input_and_historical_window(tmp_path):
    provider = FixtureProvider()
    engine = ResearchEngine(provider, tmp_path)
    batch = provider.history("AAA", None, None)
    bars = [bar.model_copy(update={"open": 100, "high": 100, "low": 100, "close": 100}) for bar in batch.bars]
    snapshot = {"AAA": batch.model_copy(update={"bars": bars})}
    neutral = engine.research(["AAA"], batches=snapshot)[0]
    assert neutral.fused_signal.direction == SignalDirection.NEUTRAL
    assert "0.00%" in neutral.trend_view
    future = engine.research(["AAA"], batches=snapshot, cutoff=provider.now - timedelta(seconds=1))[0]
    assert "FUTURE_INFORMATION" in future.candidate_reason
    assert not future.fused_signal.sources
    with pytest.raises(ValueError, match="aware"):
        engine.research(["AAA"], batches=snapshot, cutoff=datetime(2020, 1, 1))


def test_fusion_direct_evidence_outweighs_copy_and_respects_zero_reliability():
    observed = signal("source", SignalDirection.BULLISH, "bar").model_copy(update={"reliability": 0})
    copy = signal("copy", SignalDirection.BEARISH, "copy").model_copy(
        update={"data_quality": DataQuality.MODEL_INFERENCE, "derived_from": ["bar"]}
    )
    fixture = signal("fixture", SignalDirection.BEARISH, "fixture").model_copy(
        update={"data_quality": DataQuality.FIXTURE}
    )
    engine = SignalFusionEngine()
    for signals in ([copy, fixture, observed], [observed, copy, fixture]):
        result = engine.fuse("AAA", signals)
        assert result.direction == SignalDirection.BULLISH
        assert result.research_confidence == 0
        assert result.sources == ["source"]
        assert len(result.conflicts) == 2
    assert engine.fuse("AAA", [copy]).direction == SignalDirection.INSUFFICIENT_EVIDENCE
    future = observed.model_copy(update={"known_at": datetime.now(UTC) + timedelta(days=1)})
    assert not engine.fuse("AAA", [future]).sources


def test_mcp_job_joins_only_concurrent_duplicates_and_survives_reconnect(tmp_path):
    jobs = JobManager(max_jobs=2, max_workers=1, home=tmp_path)
    gate = threading.Event()
    started = threading.Event()

    def work():
        started.set()
        assert gate.wait(5)
        return {"status": "PARTIAL", "value": 4}

    first = jobs.submit(work, key="study-A")
    assert started.wait(2)
    try:
        assert jobs.submit(work, key="study-A") == first
        queued = jobs.submit(work, key="study-B")
        assert jobs.cancel(queued)["status"] == "CANCELLED"
    finally:
        gate.set()
        jobs._executor.shutdown(wait=True)
    second = JobManager(home=tmp_path)
    try:
        state = second.status(first)
        assert state == jobs.status(first)
        assert state["status"] == "DEGRADED" and state["result"]["value"] == 4
        assert second.status(queued)["status"] == "CANCELLED"
        assert second.status("../private")["status"] == "FAILED"
        assert second.submit(work, key="study-A") != first
    finally:
        second.close()


def test_store_lease_survives_competing_submissions_and_expires_without_retry(tmp_path):
    stores = [PersistentTaskStore(tmp_path, framework_id="test") for _ in range(2)]

    def submit(index):
        return stores[index].create(
            idempotency_key="same", request={"test": "payload"},
            framework_version="test", config_hash="cfg", owner_id=str(index),
        )

    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = workers.map(submit, (0, 1))
    assert first["owner_id"] == second["owner_id"]
    task_id = first["task_id"]
    stores[0].update(task_id, status="RUNNING")
    reopened = PersistentTaskStore(tmp_path, framework_id="test")
    assert reopened.get(task_id)["status"] == "RUNNING"
    with closing(sqlite3.connect(reopened.database)) as db, db:
        db.execute("UPDATE external_tasks SET heartbeat='2000-01-01' WHERE task_id=?", (task_id,))
    assert reopened.get(task_id)["status"] == "INTERRUPTED"
    assert stores[0].update(task_id, status="COMPLETED")["status"] == "INTERRUPTED"


def test_invalid_and_mixed_agent_terminals_cannot_be_reported_as_success():
    parser = TradingAgentsEventParser()
    parser.feed(envelope(0, {"type": "session.started"}) + "\n")
    parser.feed(envelope(1, {"type": "turn.completed"}, session="wrong") + "\n")
    assert parser.result(exit_code=0).status == "UNKNOWN"
    parser.feed(envelope(1, {"type": "turn.failed"}) + "\n")
    parser.feed(envelope(1, {"type": "turn.completed"}) + "\n")
    result = parser.result(exit_code=0)
    assert result.status == "FAILED"
    assert "SESSION_MISMATCH" in result.diagnostics
    assert "EVENT_SEQUENCE_OUT_OF_ORDER" in result.diagnostics
    capped = TradingAgentsEventParser()
    capped.feed(envelope(0, {"type": "agent.capped"}) + "\n")
    assert capped.result(exit_code=0).status == "PARTIAL"


def test_cli_configuration_is_not_authentication_or_permission_to_pass_secrets(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("TAURIC_API_KEY", "example-test-value")
    adapter = TradingAgentsCLIAdapter(tmp_path)
    try:
        auth = adapter.authentication_status()
        assert auth.status == "CONFIGURED"
        assert IntegrationMaturity.AUTHENTICATED not in auth.maturity
        assert "example-test-value" not in str(auth)
        args = _command({"runtime": "wsl2", "distribution": "Ubuntu-24.04", "prompt": "AAA", "timeout_seconds": 35})
        assert "question.time=30s" in args and "question.steps=30" in args and "question.tokens=50000" in args
        assert "example-test-value" not in str(args)
    finally:
        adapter.close()
    value = json.dumps({"api_key": "secret1", "url": "https://example.invalid?token=secret2&x=y"})
    sanitized = WorkerSupervisor._redact(value, ())
    assert "secret1" not in sanitized and "secret2" not in sanitized
    assert json.loads(sanitized)["url"].endswith("&x=y")


async def test_danelfin_concurrent_calls_join_one_request_before_budget_check(monkeypatch):
    install_lifecycle_doubles(monkeypatch, "none")
    adapter = DanelfinAdapter(api_key="test-only", monthly_budget=1, min_interval=0.01)
    adapter._last_request = time.monotonic()
    calls = await asyncio.gather(*(adapter.capability("ranking") for _ in range(4)))
    assert all(call["status"] == "OK" for call in calls)
    assert adapter.quota["requests"] == 1
    assert (await adapter.capability("screening"))["status"] == "RATE_LIMITED"


def test_output_limit_stops_noisy_process_before_deadline_and_releases_slot(tmp_path):
    def spec(code):
        return TrustedWorkerSpec(
            worker_id="test-output", executable=Path(sys.executable).name,
            fixed_args=("-c", code), allowed_root=tmp_path, working_directory=tmp_path,
            environment_keys=("PATH",), timeout_seconds=6, max_output_bytes=256,
        )
    with WorkerSupervisor(max_workers=1, max_tasks=1) as workers:
        task = workers.submit(
            spec("import time; print('x'*50000, flush=True); time.sleep(30)"),
            idempotency_key="noisy",
        )
        result = wait_for(workers, task, WorkerStatus.FAILED)
        assert result["diagnostics"] == ["WORKER_OUTPUT_LIMIT"]
        assert result["stdout"] == ""
        clean = workers.submit(spec("print(42)"), idempotency_key="clean")
        assert wait_for(workers, clean, WorkerStatus.READY)["stdout"] == "42\n"

def test_exit_two_distinguishes_invalid_options_from_empty_configuration():
    invalid = TradingAgentsEventParser()
    invalid.feed("limits.question.invalid: not a limit", stream="stderr")
    assert invalid.result(exit_code=2).status == "FAILED"
    unauthenticated = TradingAgentsEventParser()
    unauthenticated.feed("No model is set yet.", stream="stderr")
    assert unauthenticated.result(exit_code=2).status == "AUTHORIZATION_REQUIRED"


async def test_stale_external_score_is_omitted_and_never_used_as_a_price(monkeypatch):
    adapter = DanelfinAdapter(api_key="test-only")
    when = datetime.now(UTC) - timedelta(days=3)
    async def call(*args):
        return Status.OK, {"symbol": "AAA", "ai_score": 7.0, "date": when.isoformat()}, []

    monkeypatch.setattr(adapter, "_call", call)
    stale = await adapter.score("AAA")
    assert stale["status"] == "STALE"
    assert "signal" not in stale
    when = datetime.now(UTC) - timedelta(minutes=20)
    current = await adapter.score("AAA")
    assert current["status"] == "OK"
    assert current["signal"]["data_quality"] == "MODEL_INFERENCE"
    assert current["signal"]["known_at"] > current["signal"]["observed_at"]


def test_danelfin_will_not_join_different_symbols_or_accept_a_malformed_date():
    adapter = DanelfinAdapter(api_key="test-only")
    row = {"symbol": "AAA", "score": 7, "date": "2023-01-01"}
    other = {**row, "symbol": "BBB"}
    observation, _, _ = adapter._parse_score("AAA", {"records": [row, other]})
    assert observation and observation.symbol == "AAA"
    for malformed in (
        {"profile": {"symbol": "AAA"}, "score": other},
        {"records": [row, {**row, "score": 5}]},
        {**row, "date": "2023-01-01-not-a-date"},
    ):
        observation, parsed, diagnostics = adapter._parse_score("AAA", malformed)
        assert observation is None and parsed is None and diagnostics
