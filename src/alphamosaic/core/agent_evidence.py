"""Small host-model views of a single, integrity-checked study.

Pointers are relative to the immutable run directory. Never return raw provider
responses, credentials, model prompts, fill ledgers or machine-local paths.
"""

import json
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from alphamosaic.core.contracts import DataBatch, ScanReport
from alphamosaic.data.validation import validate_batch
from alphamosaic.evaluation.consistency import paired_consistency
from alphamosaic.factors.engine import FactorEngine

Record = dict[str, Any]
MAX_EVIDENCE_BYTES = 8192
_METRICS = ("return", "max_drawdown", "volatility", "sharpe", "cagr")
_RANK_FACTORS = ("momentum_63d", "relative_strength_spy_63d", "trend_20_60",
                 "volatility_63d", "max_drawdown", "liquidity_20d_usd")


def _pick(record: Record, *keys: str) -> Record:
    return {key: record[key] for key in keys if key in record}


def _diagnostics(values: list[str]) -> list[str]:
    return [item[:120] for item in values[:6]]


def _benchmark_validity(study: Record) -> Record:
    return {name: _pick(item, "status", "provider_status", "basis", "flags")
            for name, item in study["benchmark_validity"].items()}


def _overview(study: Record, refs: list[str]) -> Record:
    refs.extend(["study.json#/ranking", "study.json#/exclusions", "study.json#/benchmark_validity"])
    ranking = [
        {
            **_pick(item, "ticker", "rank", "score", "factor_coverage", "data_quality", "ranking_status"),
            "factors": _pick(item["factors"], *_RANK_FACTORS),
        }
        for item in study["ranking"]
    ]
    return {
        **_pick(study, "universe", "source", "scan_status", "exclusions", "parameters",
                "frozen_signal_ids", "freeze_requested"),
        "ranking": ranking,
        "ranking_method": study["ranking"][0]["ranking_method"] if ranking else None,
        "score_type": study["ranking"][0]["score_type"] if ranking else None,
        "benchmark_validity": _benchmark_validity(study),
        "portfolio_status": study["portfolio"]["status"],
        "replay_status": study["strategy"].get("execution_status", study["strategy"]["status"]),
        "walk_forward_status": study["strategy"].get("result", {}).get("walk_forward", {}).get("status"),
        "warnings": _diagnostics(study["warnings"]),
    }


def _stock(study: Record, report: ScanReport, symbol: str, refs: list[str]) -> Record:
    raw = report.source_batches.get(symbol)
    reasons = report.exclusions.get(symbol)
    if not raw or symbol not in report.universe_symbols or reasons:
        if reasons:
            refs.append(f"study.json#/exclusions/{symbol}")
        return {"symbol": symbol, "status": "MISSING", "snapshot": None, "factors": {},
                "rank": None, "score": None, "signal": None,
                "diagnostics": _diagnostics(reasons or ["NOT_IN_STUDY"])}
    batch = DataBatch.model_validate(raw)
    if (not batch.identity or batch.identity.symbol != symbol or batch.status.value != "OK"
            or validate_batch(batch.identity, batch.bars, report.cutoff)
            or batch.bars[-1].data_quality.value in {"MODEL_INFERENCE", "MISSING"}):
        raise ValueError("invalid saved security")
    latest = batch.bars[-1]
    refs.append(f"report.json#/report/source_batches/{symbol}/bars/{len(batch.bars) - 1}")
    item: Record = {}
    for index, candidate in enumerate(study["ranking"]):
        if candidate["ticker"] == symbol:
            item = candidate
            refs.extend([f"study.json#/ranking/{index}", f"report.json#/report/candidates/{index}/factor_evidence"])
            break
    signal = None
    risks = list(item.get("risks", []))
    for index, decision in enumerate(study["research"]):
        if decision["symbol"] == symbol:
            refs.append(f"study.json#/research/{index}")
            signal = _pick(decision["fused_signal"], "direction", "horizon", "conflicts",
                           "rationale", "sources", "evidence_ids", "research_confidence")
            risks.extend(decision["downside_risks"])
            break
    if item:
        factors = item["factors"]
    else:
        # Symbols outside the requested top N have no saved rank or decision.
        # Compute their features from the same verified inputs, never from today's feed.
        benchmarks = {}
        for name in ("SPY", "QQQM"):
            if report.benchmark_validity.get(name, {}).get("status") == "VALID_PRICE_SERIES":
                ref = DataBatch.model_validate(report.source_batches[name])
                if ref.bars and ref.bars[-1].data_quality == latest.data_quality:
                    benchmarks[name] = ref.bars
                    refs.append(f"report.json#/report/source_batches/{name}/bars")
        factors = FactorEngine().calculate(batch.bars, benchmarks.get("SPY", []), batch.fundamentals,
                                           benchmarks.get("QQQM", []), report.cutoff)
        refs.append(f"report.json#/report/source_batches/{symbol}")
    return {
        "symbol": symbol,
        "identity": _pick(batch.identity.model_dump(mode="json"), "exchange", "currency", "security_type",
                          "identity_verified", "identity_source"),
        "snapshot": _pick(latest.model_dump(mode="json"), "session", "source", "open", "high", "low",
                          "close", "volume", "currency", "adjustment_policy", "known_at", "observed_at",
                          "data_quality", "pit_status"),
        "rank": item.get("rank"), "score": item.get("score"), "score_type": item.get("score_type"),
        "factor_coverage": item.get("factor_coverage"), "factors": factors,
        "factor_origin": "SAVED_RANKING" if item else "RECOMPUTED_FROM_SNAPSHOT_OUTSIDE_TOP",
        "missing_fields": [name for name, value in factors.items() if value is None],
        "signal": signal, "risks": list(dict.fromkeys(risks)),
    }


def _comparisons(values: Record) -> Record:
    return {
        name: _pick(data, *_METRICS, "excess_return", "beta", "tracking_error", "information_ratio")
        for name, data in values.items()
    }


def _strategy(study: Record, refs: list[str]) -> Record:
    evaluation = study["strategy"]
    result = evaluation.get("result", {})
    walk = result.get("walk_forward", {})
    refs.extend(["study.json#/parameters", "study.json#/strategy"])
    if result:
        refs.extend(["study.json#/strategy/result/benchmarks", "study.json#/strategy/result/walk_forward"])
    windows = walk.get("folds", [])
    return {
        "parameters": study["parameters"], "universe": study["universe"],
        "evaluation_status": evaluation["status"],
        "replay_status": evaluation.get("execution_status"),
        "provider_failures": evaluation.get("provider_failures", {}),
        "diagnostics": _diagnostics(evaluation.get("diagnostics", [])),
        **_pick(result, "observations", "fees_usd", "slippage_cost_usd", "spread_cost_usd",
                "total_execution_cost_usd", "turnover", "fill_count", "execution_status",
                "net_return_after_costs", "benchmark_method", "benchmark_status"),
        "metrics": result.get("metrics"),
        "benchmarks": _comparisons(result.get("benchmarks", {})),
        "benchmark_validity": _benchmark_validity(study),
        "walk_forward": {
            **_pick(walk, "status", "reason", "in_sample", "observations", "pooled_metrics",
                    "folds_with_fills", "unscored_trailing_sessions", "benchmark_folds_covered",
                    "limitations"),
            "benchmark_consistency": _compact_consistency(walk),
            "pooled_benchmarks": _comparisons(walk.get("pooled_benchmarks", {})),
            **_control(walk),
            "fold_count": len(windows),
            "folds": [{
                **_pick(fold, "test_start", "test_end", "fills", "observations", "total_execution_cost_usd"),
                "metrics": _pick(fold["metrics"], "return", "max_drawdown"),
                "benchmark_returns": _benchmark_returns(fold),
            } for fold in windows[:8]],
        } if walk else None,
    }


def _source_url(url: str) -> str | None:
    # Query parameters can contain provider credentials. The report pointer
    # identifies the exact locally saved request without exporting them.
    parts = urlsplit(url)
    if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password:
        return None
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _sources(report: ScanReport, symbol: str | None, refs: list[str]) -> Record:
    rows = []
    candidates = [(index, item) for index, item in enumerate(report.evidence)
                  if symbol is None or item.symbol == symbol]
    if symbol is None:
        # Prefer one successful observation for each symbol for a compact index.
        selected = {}
        for index, item in candidates:
            if item.symbol not in selected or item.status.value == "OK":
                selected[item.symbol] = index, item
        candidates = list(selected.values())
    for index, item in candidates[:13]:
        ref = f"report.json#/report/evidence/{index}"
        refs.append(ref)
        row = {
            "symbol": item.symbol, "source": item.source, "source_url": _source_url(item.source_url),
            "known_at": item.known_at.isoformat(), "status": item.status.value,
            "data_quality": item.data_quality.value, "pit_status": item.pit_status,
            "adjustment_policy": item.adjustment_policy, "row_count": item.row_count,
            "cache": item.provenance.get("cache"), "currency": item.currency,
            "last_session": item.provenance.get("last_session"),
        }
        if symbol is not None:
            row.update(first_session=item.provenance.get("first_session"), completed_at=item.completed_at.isoformat(),
                       observed_at=item.observed_at.isoformat(), endpoint=item.endpoint,
                       license_scope=item.license_scope, diagnostics=_diagnostics(item.diagnostics))
        rows.append(row)
    return {
        "symbol": symbol, "sources": rows, "truncated": len(rows) < len(candidates),
        "scope": "SYMBOL_REQUESTS" if symbol else "ONE_REQUEST_PER_SYMBOL",
        **({} if rows else {"status": "MISSING", "diagnostics": ["NO_PROVIDER_EVIDENCE"]}),
    }


def project_evidence(
    study: Record, section: str, symbol: str | None, report: ScanReport | None,
) -> Record:
    refs: list[str] = []
    if section == "overview":
        payload = _overview(study, refs)
    elif section == "stock" and symbol and report:
        payload = _stock(study, report, symbol, refs)
    elif section == "portfolio":
        refs.append("study.json#/portfolio")
        payload = {"portfolio": study["portfolio"]}
    elif section == "selection":
        if study.get("selection"):
            refs.extend(["study.json#/selection", "study.json#/selection_forward"])
            payload = {"selection": study["selection"],
                       "forward_status": study["selection_forward"]["status"]}
        else:
            payload = {"status": "MISSING", "diagnostics": ["NO_SELECTION_EVIDENCE"]}
    elif section == "strategy":
        payload = _strategy(study, refs)
    elif section == "sources" and report:
        payload = _sources(report, symbol, refs)
    else:
        raise ValueError("unsupported study section or missing symbol")
    state = {
        "run_id": study["run_id"], "section": section, "cutoff": study["cutoff"],
        "citation": f"stock:{symbol}" if section == "stock" else section,
        "status": "READY" if study["status"] == "COMPLETED" else "DEGRADED",
        "study_status": study["status"], "acceptance": study["acceptance"],
        "broker_enabled": False, "alpha_status": study["alpha_status"], "evidence_refs": refs,
        **payload,
    }
    if len(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_EVIDENCE_BYTES:
        return {
            **_pick(state, "run_id", "section", "cutoff", "study_status", "acceptance",
                    "broker_enabled", "alpha_status", "evidence_refs"),
            "status": "DEGRADED", "diagnostics": ["SECTION_EXCEEDS_LIMIT"],
        }
    return state


def _benchmark_returns(fold: Record) -> Record:
    return {name: values.get("return") for name, values in fold.get("benchmarks", {}).items()}


def _window_totals(windows: list[Record]) -> Record:
    # Each fold restarts its cash. These are sums across independent experiments.
    totals = {}
    for k in ("fills", "total_execution_cost_usd"):
        totals[k] = (sum(w[k] for w in windows)
                     if windows and all(w.get(k) is not None for w in windows) else None)
    return totals


def _paired_folds(left: Record, right: Record) -> list[Record] | None:
    a = left.get("result", {}).get("walk_forward", {}).get("folds", [])
    b = right.get("result", {}).get("walk_forward", {}).get("folds", [])
    if not a or len(a) != len(b):
        return None
    out = []
    for base, case in zip(a, b, strict=True):
        if any(base[k] != case[k] for k in ("test_start", "test_end", "observations")):
            return None
        benchmarks = _benchmark_returns(base)
        out.append({
            "start": base["test_start"], "end": base["test_end"],
            "baseline": base["metrics"]["return"], "scenario": case["metrics"]["return"],
            "benchmarks": benchmarks if benchmarks == _benchmark_returns(case) else None,
        })
    return out


def _compact_consistency(walk: Record) -> Record:
    """Derive comparisons for old studies without mutating the signed snapshot."""
    pairs = walk.get("benchmark_consistency")
    folds = walk.get("folds", [])
    if pairs is None and folds:
        sizes = {f["observations"] for f in folds}
        if len(sizes) != 1:
            return {}
        pairs = {
            symbol: paired_consistency(
                [f["metrics"]["return"] for f in folds],
                [_benchmark_returns(f).get(symbol) for f in folds],
                folds[0]["observations"],
                traded=any(f["fills"] for f in folds),
            )
            for symbol in walk.get("benchmark_folds_covered", {})
        }
    return {
        name: _pick(row, "status", "windows", "covered", "wins", "mean_excess", "worst_excess")
        for name, row in (pairs or {}).items()
    }


def _control(walk: Record) -> Record:
    if "same_universe_control" not in walk:
        return {}
    return {"same_universe_control": _pick(
        walk["same_universe_control"], "status", "strategy", "pooled_return", "strategy_minus_passive",
    )}


def _scenario_metrics(evaluation: Record, parameters: Record) -> Record:
    result = evaluation.get("result", {})
    walk = result.get("walk_forward", {})
    return {
        "evaluation_status": evaluation["status"],
        "parameters": _pick(parameters, "strategy", "fee_bps", "slippage_bps"),
        "metrics": _pick(result["metrics"], *_METRICS) if result else None,
        "benchmarks": _comparisons(result.get("benchmarks", {})),
        "net_return_after_costs": result.get("net_return_after_costs"),
        "total_execution_cost_usd": result.get("total_execution_cost_usd"),
        "turnover": result.get("turnover"),
        "fill_count": result.get("fill_count"), "observations": result.get("observations"),
        "walk_forward": {
            **_pick(walk, "status", "reason", "observations", "folds_with_fills", "unscored_trailing_sessions"),
            "benchmark_consistency": _compact_consistency(walk),
            **_control(walk),
            **_window_totals(walk.get("folds", [])),
            "fold_count": len(walk.get("folds", [])),
            "pooled_metrics": _pick(walk["pooled_metrics"], *_METRICS) if walk.get("pooled_metrics") else None,
            "pooled_benchmarks": _comparisons(walk.get("pooled_benchmarks", {})),
        } if walk else None,
        "provider_failures": evaluation.get("provider_failures", {}),
        "diagnostics": _diagnostics(evaluation.get("diagnostics", [])),
    }


def _difference(left: Record, right: Record, fields: tuple[str, ...]) -> Record:
    return {k: (right[k] - left[k] if right.get(k) is not None and left.get(k) is not None else None)
            for k in fields}


def scenario_comparison(
    study: Record, baseline: Record, alternative: Record, parameters: Record, runtime: str,
) -> Record:
    """Parameter effects only. Each comparison uses one snapshot and one engine version."""
    old = _scenario_metrics(baseline, study["parameters"])
    new = _scenario_metrics(alternative, parameters)
    comparable = bool(old["metrics"] and new["metrics"] and old["observations"] == new["observations"])
    paired = _paired_folds(baseline, alternative)
    delta = None
    if comparable:
        first = old["walk_forward"] or {}
        second = new["walk_forward"] or {}
        pooled = None
        if (paired and first.get("pooled_metrics") and second.get("pooled_metrics")
                and first["observations"] == second["observations"]
                and first["fold_count"] == second["fold_count"]):
            pooled = _difference(first["pooled_metrics"], second["pooled_metrics"], _METRICS)
        delta = {
            **_difference(old, new, ("net_return_after_costs", "total_execution_cost_usd", "fill_count", "turnover")),
            "metrics": _difference(old["metrics"], new["metrics"], _METRICS),
            "pooled_metrics": pooled,
        }
    versions = {"study": study.get("version"), "runtime": runtime}
    summary = {
        **_pick(study, "run_id", "cutoff", "acceptance", "universe", "alpha_status"),
        "status": "READY" if comparable else "DEGRADED",
        "study_status": study["status"], "broker_enabled": False,
        "versions": versions, "baseline_recomputed": study.get("version") != runtime,
        "baseline": old, "scenario": new, "delta": delta,
        "delta_basis": "SCENARIO_MINUS_BASELINE", "paired_fold_returns": paired,
        "paired_folds_truncated": False,
        "evidence_refs": ["study.json#/parameters", "study.json#/strategy", "report.json#/report/source_batches"],
        "limitations": [
            "Exploratory historical replay of the original pre-ranking universe. Revised data and survivor bias may apply.",
            "Returns are fractions after execution costs. Benchmarks are frictionless price series.",
            "OOS folds start with fresh cash. Repeated scenarios are not independent tests or forward performance.",
        ],
    }
    if study.get("version") != runtime:
        saved = study["strategy"].get("result", {})
        summary["recorded_baseline"] = _pick(saved, "metrics", "total_execution_cost_usd", "observations")
    while paired and len(json.dumps(summary, separators=(",", ":")).encode()) > MAX_EVIDENCE_BYTES:
        paired.pop()
        summary["paired_folds_truncated"] = True
    return summary
