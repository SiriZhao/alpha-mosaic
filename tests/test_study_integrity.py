"""Checksum-valid fixture bundles must still describe eligible data and the same replay."""

from copy import deepcopy
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from test_agent_profile import call, connection
from test_study_workflow import CountingHistory

from alphamosaic.core.contracts import ScanReport
from alphamosaic.core.service import ApplicationService
from alphamosaic.mcp.server import create_server


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    service = ApplicationService(tmp_path_factory.mktemp("snapshot"), CountingHistory())
    run = service.study(["AAA", "BBB"])["run_id"]
    study, scan, ledger = service.store.study_snapshot(run)
    assert study["status"] == "COMPLETED" and study["acceptance"] == "FIXTURE"
    return study, scan.model_dump(mode="json"), ledger


def _publish(service, study, scan, ledger):
    """Use the normal writer so file-hash corruption cannot explain a rejection."""
    run = uuid4().hex
    study["run_id"] = scan["run_id"] = run
    service.store.save(ScanReport.model_validate(scan), study=study, ledger=ledger)
    assert service.study_report(run)["run_id"] == run
    return run


def _assert_rejected(tmp_path, study, scan, ledger):
    provider = CountingHistory()
    service = ApplicationService(tmp_path, provider)
    # A matching second run must not make a bad input or fabricated delta comparable.
    runs = [_publish(service, study, scan, ledger) for _ in range(2)]
    assert service.verify_study(runs[0])["status"] == "DEGRADED"
    compared = service.compare_studies(runs)
    assert compared["status"] == "BLOCKED"
    assert not compared["comparable"] and compared["deltas"] is None
    assert service.register_study_dataset(runs[0])["status"] == "BLOCKED"
    assert not (tmp_path / "datasets").exists()
    assert not provider.calls


@pytest.mark.parametrize("fault", [
    "fee", "nav", "share", "broker", "weight", "dates", "null", "ambiguous",
])
async def test_failed_integrity_cannot_be_bypassed_by_agent_sections(tmp_path, snapshot, fault):
    """Use normal publication so a valid file checksum cannot mask a contradictory claim."""
    study, scan, ledger = deepcopy(snapshot)
    assert ledger
    portfolio = study["portfolio"]
    if fault == "fee":
        ledger["config"]["fee_bps"] += 1
    elif fault == "nav":
        ledger["equity"][-1]["nav"] *= 1.2
    elif fault == "share":
        portfolio["variance_contribution"]["AAA"] = -99.0
    elif fault == "broker":
        portfolio["broker_enabled"] = True
    elif fault == "weight":
        portfolio["weights"]["AAA"] = True
    elif fault == "dates":
        portfolio["worst_5_session_window"]["start"] = portfolio["end"]
    elif fault == "null":
        portfolio["annualized_volatility"] = None
    provider = CountingHistory()
    service = ApplicationService(tmp_path, provider)
    key = _publish(service, study, scan, ledger)
    if fault == "ambiguous":
        (tmp_path / "archive-studies" / key).mkdir(parents=True)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    async with connection(create_server(service, profile="evidence")) as evidence:
        receipt = await call(evidence, "verify_study", run_id=key)
        assert receipt["status"] == "DEGRADED" and "metrics" not in receipt
    async with connection(create_server(service, profile="agent")) as agent:
        for section in ("overview", "portfolio", "strategy", "sources"):
            result = await call(agent, "research_evidence", run_id=key, section=section)
            assert result["status"] == "DEGRADED" and result["broker_enabled"] is False
            assert not {"portfolio", "metrics", "sources", "ranking"}.intersection(result)
        case = await call(agent, "research_scenario", run_id=key, fee_bps=9)
        assert case["status"] in {"DEGRADED", "INVALID_INPUT"} and case.get("delta") is None
        assert "scenario" not in case and "baseline" not in case
        history = await call(agent, "research_recall")
        assert history["studies"] == [] and history["unverified_run_ids"] == [key]
        note = await call(agent, "research_note", run_id=key, thesis="x", countercase="y",
                          invalidation="z", citations=["portfolio"])
        assert note["status"] == "FAILED"
    assert service.register_study_dataset(key)["status"] == "BLOCKED"
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert not provider.calls


def test_rounding_tolerance_preserves_signed_and_zero_contributions(tmp_path, snapshot):
    study, scan, ledger = deepcopy(snapshot)
    study["portfolio"]["variance_contribution"]["AAA"] += 1e-14
    service = ApplicationService(tmp_path, CountingHistory())
    key = _publish(service, study, scan, ledger)
    assert service.verify_study(key)["status"] == "READY"
    assert service.research_evidence(key, "portfolio")["portfolio"] == study["portfolio"]


@pytest.mark.parametrize(("target", "change"), [
    ("bar", {"currency": "EUR"}),
    ("bar", {"symbol": "BBB"}),
    ("bar", {"data_quality": "MODEL_INFERENCE"}),
    ("bar", {"observed_at": "1990-01-02T21:00:00Z"}),
    ("bar", {"low": -1}),
    ("bar", {"adjustment_policy": "RAW"}),
    ("identity", {"symbol": "BBB"}),
    ("identity", {"identity_verified": False}),
    ("identity", {"active": False}),
    ("identity", {"exchange": "UNSUPPORTED"}),
    ("benchmark", {"status": "TIMEOUT"}),
    ("benchmark_result", {"return": 123.0}),
    ("strategy", {"acceptance": "MISSING"}),
    ("strategy", {"execution_status": "FAILED"}),
    ("strategy", {"broker_enabled": True}),
    ("params", {"fee_bps": -1}),
    ("result", {"observations": -1}),
    ("result", {"fill_count": -1}),
    ("result", {"total_execution_cost_usd": -1}),
    ("metrics", {"cagr": 123.0}),
    ("ledger", {"acceptance": "REAL_RECONSTRUCTED"}),
    ("ledger", {"broker_enabled": True}),
    ("ledger_config", {"slippage_bps": 20}),
    ("equity", {"nav": 1.0}),
    ("equity", {"session": "1990-01-02"}),
], ids=lambda item: ",".join(item) if isinstance(item, dict) else None)
def test_inconsistent_snapshot_has_no_deltas_or_dataset(tmp_path, snapshot, target, change):
    study, scan, ledger = deepcopy(snapshot)
    prices = scan["source_batches"]
    strategy = study["strategy"]
    targets = {
        "bar": prices["AAA"]["bars"][0],
        "identity": prices["AAA"]["identity"],
        "benchmark": prices["SPY"],
        "benchmark_result": strategy["result"]["benchmarks"]["SPY"],
        "strategy": strategy,
        "params": study["parameters"],
        "result": strategy["result"],
        "metrics": strategy["result"]["metrics"],
        "ledger": ledger,
        "ledger_config": ledger["config"],
        "equity": ledger["equity"][-1],
    }
    targets[target].update(change)
    _assert_rejected(tmp_path, study, scan, ledger)


@pytest.mark.parametrize("case", ["known_at", "as_of", "identity", "provider", "stale", "early"])
def test_market_availability_uses_the_original_cutoff(tmp_path, snapshot, case):
    study, scan, ledger = deepcopy(snapshot)
    future = (datetime.fromisoformat(study["cutoff"]) + timedelta(days=1)).isoformat()
    batch = scan["source_batches"]["AAA"]
    bar = batch["bars"][0]
    if case == "known_at":
        bar.update(known_at=future, as_of=future)
    elif case == "as_of":
        bar.update(as_of=future)
    elif case == "identity":
        batch["identity"].update(as_of=future)
    elif case == "provider":
        batch["evidence"][0].update(known_at=future, as_of=future)
    elif case == "stale":
        scan["source_batches"]["SPY"]["bars"].pop()
    else:
        bar["known_at"] = (datetime.fromisoformat(bar["observed_at"]) - timedelta(hours=1)).isoformat()
    _assert_rejected(tmp_path, study, scan, ledger)


def test_no_replay_requires_an_explicitly_incomplete_study(tmp_path, snapshot):
    study, scan, _ = deepcopy(snapshot)
    study["strategy"].pop("result")
    _assert_rejected(tmp_path, study, scan, None)
    service = ApplicationService(tmp_path, CountingHistory())
    study["status"] = "DEGRADED"
    key = _publish(service, study, scan, None)
    receipt = service.verify_study(key)
    assert receipt["status"] == "READY" and receipt["study_status"] == "DEGRADED"
    assert receipt["observations"] is None and receipt["metrics"]["total_return"] is None
    assert service.register_study_dataset(key)["status"] == "BLOCKED"


def test_source_and_order_are_per_study_while_identical_prices_are_shared(tmp_path, snapshot):
    provider = CountingHistory()
    service = ApplicationService(tmp_path, provider)
    study, scan, ledger = deepcopy(snapshot)
    first = _publish(service, study, scan, ledger)
    second = _publish(service, study, scan, ledger)
    matched = service.compare_studies([first, second])
    assert matched["comparable"] and set(matched["deltas"][0]["minus_reference"].values()) == {0}
    before = service.register_study_dataset(first)
    assert before["status"] == "READY"
    # Additional diagnostics on a non-transferred benchmark do not change daily prices.
    scan["source_batches"]["QQQM"]["evidence"][0]["provenance"]["review"] = "fixture"
    changed = _publish(service, study, scan, ledger)
    receipt = service.register_study_dataset(changed)
    assert receipt["status"] == "READY" and receipt["dataset_id"] == before["dataset_id"]
    assert receipt["run_id"] == changed and receipt["source_digest"] != before["source_digest"]
    assert "input_digest" in service.compare_studies([first, changed])["differences"]
    study["universe"].reverse()
    study["strategy"]["symbols"].reverse()
    scan["universe_symbols"].reverse()
    reordered = _publish(service, study, scan, ledger)
    again = service.register_study_dataset(reordered)
    assert again["dataset_id"] == before["dataset_id"] and again["symbols"] == ["BBB", "AAA"]
    assert len(service.research_datasets()) == 1 and not provider.calls


def test_an_unused_failed_benchmark_does_not_invalidate_the_price_panel(tmp_path, snapshot):
    service = ApplicationService(tmp_path, CountingHistory())
    study, scan, ledger = deepcopy(snapshot)
    result = study["strategy"]["result"]
    result["benchmarks"].pop("QQQM")
    result["benchmark_status"].pop("QQQM")
    scan["source_batches"]["QQQM"] = {"status": "TIMEOUT", "evidence": []}
    study["strategy"]["provider_failures"] = {"QQQM": "TIMEOUT"}
    run = _publish(service, study, scan, ledger)
    assert service.verify_study(run)["benchmarks"] == ["SPY"]
    assert service.register_study_dataset(run)["status"] == "READY"
    result["benchmarks"].clear()
    result["benchmark_status"].clear()
    left = _publish(service, study, scan, ledger)
    right = _publish(service, study, scan, ledger)
    compared = service.compare_studies([left, right])
    assert compared["status"] == "NOT_COMPARABLE" and compared["deltas"] is None
