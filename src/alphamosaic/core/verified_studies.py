"""Bounded receipts for comparing saved runs without selecting a winner or fetching quotes."""

from __future__ import annotations

import math
import re
from typing import Any

from alphamosaic.backtesting.models import ReplayDataset, ReplayResult
from alphamosaic.core.contracts import DataBatch, DataQuality, ScanReport, Status
from alphamosaic.data.datasets import content_hash
from alphamosaic.data.validation import validate_batch
from alphamosaic.evaluation.analytics import returns_metrics
from alphamosaic.evaluation.validation import returns_of
from alphamosaic.portfolio.risk import portfolio_snapshot

Record = dict[str, Any]


def _metrics(raw: Record, *, archive: bool = False) -> Record:
    fields = ("cagr", "max_drawdown", "total_return" if archive else "return")
    result = {}
    for key in fields:
        value = raw.get(key)
        if value is not None and (type(value) not in (float, int) or not math.isfinite(value)):
            raise ValueError("Invalid metric")
        result["total_return" if key == "return" else key] = value
    return result


def _agrees(saved: float | None, computed: float | None) -> bool:
    """Allow rounding in compounded returns, while preserving missing values."""
    if saved is None or computed is None:
        return saved is computed
    return type(saved) in (int, float) and math.isclose(saved, computed, rel_tol=1e-10, abs_tol=1e-12)


def _same_projection(saved: Any, expected: Any) -> bool:
    """Compare calculated numbers with rounding tolerance, preserving nulls, keys and types."""
    if isinstance(expected, dict):
        return (isinstance(saved, dict) and saved.keys() == expected.keys()
                and all(_same_projection(saved[k], v) for k, v in expected.items()))
    if isinstance(expected, list):
        return (isinstance(saved, list) and len(saved) == len(expected)
                and all(_same_projection(x, y) for x, y in zip(saved, expected, strict=True)))
    if isinstance(expected, float):
        return _agrees(saved, expected)
    return type(saved) is type(expected) and saved == expected


def _check_prices(
    study: Record, scan: ScanReport, replay: Record, batches: dict[str, DataBatch] | None,
) -> None:
    """Check only holdings and benchmarks actually used. Failed adapter inputs stay auditable."""
    universe = scan.universe_symbols
    names = replay["benchmarks"]
    if (not universe or len(set(universe)) != len(universe) or not isinstance(names, dict)
            or set(names) - {"SPY", "QQQM"}):
        raise ValueError("Invalid market universe or benchmarks")
    required = list(dict.fromkeys([*universe, *names]))
    if batches is not None and "SPY" not in required:
        # Registration always transfers SPY even if the original benchmark was unavailable.
        required.append("SPY")
    sessions = None
    basis = None
    expected = ({DataQuality.FIXTURE} if study["acceptance"] == "FIXTURE" else
                {DataQuality.REAL, DataQuality.HISTORICAL, DataQuality.DELAYED})
    for symbol in required:
        batch = batches[symbol] if batches is not None else DataBatch.model_validate(
            scan.source_batches[symbol]
        )
        if batch.status != Status.OK or batch.identity is None or batch.identity.symbol != symbol:
            raise ValueError("Incomplete or mismatched market input")
        bars = batch.bars
        flags = validate_batch(
            batch.identity, bars, scan.cutoff,
            purpose="PRICE_BENCHMARK" if symbol in ("SPY", "QQQM") else "PRICE_FACTORS",
        )
        # A jump remains a quality warning under the dataset's WARN policy.
        if set(flags) - {"PRICE_DISCONTINUITY_REQUIRES_REVIEW"}:
            raise ValueError("Invalid security, session, or availability in saved market prices")
        if (any(b.data_quality not in expected or b.known_at < b.observed_at
                or b.observed_at.date() != b.session for b in bars)
                or any(e.known_at > scan.cutoff or e.as_of > scan.cutoff for e in batch.evidence)):
            raise ValueError("Invalid price evidence or provider timestamp")
        window = [b.session for b in bars]
        current = (bars[0].data_quality, bars[0].adjustment_policy)
        if sessions is None:
            sessions, basis = window, current
            if len(sessions) != replay["observations"]:
                raise ValueError("Price history and replay lengths differ")
        # A reference series may start before the holdings. Only the shared window was scored.
        if symbol not in universe:
            window = [day for day in window if sessions[0] <= day <= sessions[-1]]
        if current != basis or window != sessions:
            raise ValueError("Price history or return basis differs across the saved panel")
        if symbol in names:
            reference = bars[-1].close / bars[-len(sessions)].open - 1
            if not _agrees(names[symbol]["return"], reference):
                raise ValueError("Benchmark return differs from the saved price window")


def validate_ledger(study: Record, ledger: Record | None, scan: ScanReport) -> None:
    """Reconcile saved NAV, dates and costs without rerunning a strategy or fetching prices."""
    summary = study["strategy"].get("result")
    if not summary:
        if ledger is not None or study["status"] == "COMPLETED":
            raise ValueError("Missing replay summary or unexpected ledger")
        return
    replay = ReplayResult.model_validate(ledger)
    params = study["parameters"]
    if (replay.kind != "HISTORICAL" or replay.dataset_cutoff != scan.cutoff
            or replay.strategy != params["strategy"]
            or replay.acceptance != study["strategy"]["acceptance"]
            or replay.config.fee_bps != params["fee_bps"]
            or replay.config.slippage_bps != params["slippage_bps"]
            or set(replay.adjustment_policies) != set(scan.universe_symbols)
            or len(replay.equity) != summary["observations"]
            or len(replay.fills) != summary["fill_count"]
            or not _agrees(summary["total_execution_cost_usd"],
                           replay.fees + replay.slippage_cost + replay.spread_cost)):
        raise ValueError("Ledger differs from the saved strategy, costs, or window")
    days = [point.session.isoformat() for point in replay.equity]
    for symbol in scan.universe_symbols:
        rows = scan.source_batches[symbol]["bars"]
        if (not isinstance(rows, list) or not rows or [row["session"] for row in rows] != days
                or rows[0]["adjustment_policy"] != replay.adjustment_policies[symbol]):
            raise ValueError("Ledger does not match saved price dates or adjustment")
    computed = _metrics(returns_metrics(returns_of(replay).to_numpy(dtype=float)))
    saved = _metrics(summary["metrics"])
    if any(not _agrees(saved[key], value) for key, value in computed.items()):
        raise ValueError("Reported metrics do not reconcile with the saved NAV")


def market_receipt(
    study: Record, scan: ScanReport, batches: dict[str, DataBatch] | None = None,
) -> Record:
    """Record integrity separately from market coverage, sample and investment evidence."""
    if (
        study["broker_enabled"] is not False or study["run_id"] != scan.run_id
        or study["universe"] != scan.universe_symbols or scan.cutoff.utcoffset() is None
        or study["cutoff"] != scan.cutoff.isoformat()
        or study["acceptance"] not in (scan.acceptance, "MISSING")
    ):
        raise ValueError("Inconsistent market study identity or acceptance")
    # The portfolio is a separate diagnostic. Its claims are not covered by the
    # strategy ledger, even when all file checksums and the strategy reconcile.
    holdings = {
        symbol: batches[symbol] if batches is not None else DataBatch.model_validate(
            scan.source_batches[symbol]
        )
        for symbol in scan.universe_symbols
    }
    if not _same_projection(study["portfolio"], portfolio_snapshot(holdings, scan.cutoff)):
        raise ValueError("Portfolio attribution differs from the original study inputs")
    runtime = scan.runtime_manifest
    source = runtime.get("source_sha256")
    if not isinstance(source, str) or not re.fullmatch("[0-9a-f]{64}", source):
        source = None
    if runtime.get("package_version") not in (None, study["version"]):
        raise ValueError("Inconsistent package versions")
    params = study["parameters"]
    strategy = study["strategy"]
    replay = strategy.get("result") or {}
    if any(type(cost) not in (int, float) or not 0 <= cost <= 1000
           for cost in (params["fee_bps"], params["slippage_bps"])):
        raise ValueError("Invalid study costs")
    if study["status"] == "COMPLETED" and (not replay or study["acceptance"] == "MISSING"):
        raise ValueError("Completed study lacks a replay or price evidence")
    expected = "FIXTURE" if study["acceptance"] == "FIXTURE" else "REAL_RECONSTRUCTED"
    if replay and (
        strategy["cutoff"] != study["cutoff"] or strategy["symbols"] != study["universe"]
        or strategy["strategy"] != params["strategy"] or strategy["broker_enabled"] is not False
        or strategy["execution_status"] != "COMPLETED"
        or strategy["acceptance"] != expected
        or type(replay["observations"]) is not int or replay["observations"] <= 0
        or replay["net_return_after_costs"] != replay["metrics"]["return"]
    ):
        raise ValueError("Replay does not describe the saved study")
    if study["status"] == "COMPLETED":
        _check_prices(study, scan, replay, batches)
    return {
        "kind": "MARKET", "study_status": study["status"], "acceptance": study["acceptance"],
        "cutoff": study["cutoff"], "universe": scan.universe_symbols,
        "input_digest": content_hash(scan.source_batches), "code": study["version"],
        "source_sha256": source,
        "runtime_digest": content_hash([runtime.get("python"), runtime.get("dependencies")])
                          if runtime.get("python") and runtime.get("dependencies") else None,
        "strategy": params["strategy"],
        "costs": {"fee_bps": params["fee_bps"], "slippage_bps": params["slippage_bps"]},
        "observations": replay.get("observations"),
        "benchmarks": sorted(replay.get("benchmarks") or {}),
        "benchmark_method": replay.get("benchmark_method"),
        "metrics": _metrics(replay.get("metrics") or {}),
        "evidence_refs": ["sha256.json", "report.json#/report/source_batches", "study.json#/strategy"]
                         + (["replay.json"] if replay else []),
        "integrity_scope": "STUDY_FILES_AND_SCAN_IDENTITY",
    }


def archive_receipt(result: Record) -> Record:
    primary = result["primary"]
    if (result["broker_enabled"] is not False or result["acceptance"] != "HISTORICAL_RECONSTRUCTED"
            or result["benchmark"] != "SPTR" or result["cutoff"] != result["settings"]["end"]):
        raise ValueError("Inconsistent archive basis")
    return {
        "kind": "ARCHIVE", "study_status": result["status"], "acceptance": result["acceptance"],
        "cutoff": result["cutoff"], "start": result["settings"]["start"],
        "input_digest": result["data"]["experiment_input_sha256"], "code": result["code"],
        "protocol": result["protocol"], "strategy": primary, "full": result["full"],
        "costs": {"one_way_bps": 15}, "observations": result["settings"]["sessions"],
        "benchmarks": ["SPTR", "SPY"], "benchmark_method": "SPTR",
        "metrics": _metrics(result["metrics"][primary], archive=True),
        "evidence_refs": ["sha256.json", "checkpoints.json", "result.json", "registry.json", "gates.json"],
        "integrity_scope": "ARCHIVE_AND_ALL_TRIAL_FILES",
    }


def compare(receipts: list[Record]) -> Record:
    """Match identical evidence and costs. Values are descriptive, never a search or rank."""
    result: Record = {"runs": receipts, "comparable": False, "deltas": None, "broker_enabled": False,
                      "alpha_status": "NO_DEMONSTRATED_ALPHA"}
    if any(r["status"] != "READY" for r in receipts):
        return {**result, "status": "BLOCKED", "diagnostics": ["UNVERIFIED_RUN"]}
    base = receipts[0]
    match_keys = ("kind", "acceptance", "cutoff", "start", "universe", "input_digest", "code",
                  "source_sha256", "runtime_digest", "protocol", "full", "costs", "observations", "benchmarks", "benchmark_method")
    differences = [key for key in match_keys if any(row.get(key) != base.get(key) for row in receipts[1:])]
    if any(r["study_status"] != ("COMPLETED" if r["kind"] == "MARKET" else "READY")
           or type(r["observations"]) is not int or r["observations"] <= 0
           or not r["benchmarks"] or not r["benchmark_method"]
           or r["acceptance"] == "MISSING" or not r["input_digest"] or not r["code"]
           or (r["kind"] == "MARKET" and not (r.get("source_sha256") and r.get("runtime_digest")))
           or any(v is None for v in r["metrics"].values()) for r in receipts):
        differences.append("incomplete_replay")
    if differences:
        return {**result, "status": "NOT_COMPARABLE", "differences": differences}
    return {
        **result, "status": "READY", "comparable": True, "reference_run_id": base["run_id"],
        "deltas": [
            {"run_id": row["run_id"], "minus_reference": {
                key: row["metrics"][key] - value for key, value in base["metrics"].items()
            }} for row in receipts[1:]
        ],
    }


def price_dataset(study: Record, scan: ScanReport, batches: dict[str, DataBatch]) -> ReplayDataset:
    """Transfer an entire market universe plus SPY, preserving daily availability timestamps."""
    market_receipt(study, scan, batches)
    if study["status"] != "COMPLETED" or study["acceptance"] not in ("REAL_DATA", "FIXTURE"):
        raise ValueError("A complete market study is required")
    keys = list(dict.fromkeys([*scan.universe_symbols, "SPY"]))
    if not 1 <= len(scan.universe_symbols) <= 10:
        raise ValueError("Unsupported universe")
    bars = {}
    identities = {}
    for symbol in keys:
        batch = batches[symbol]
        if batch.identity is None:
            raise ValueError("Missing market identity")
        bars[symbol] = batch.bars
        identities[symbol] = batch.identity
    return ReplayDataset(
        bars=bars, identities=identities, cutoff=scan.cutoff, mode="RECONSTRUCTED_DIAGNOSTIC",
        historical_universe_verified=False, corporate_actions_complete=False,
    )
