"""Predeclared folds, ablations and cost sensitivity, with no strategy promotion."""

import math
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from alphamosaic.backtesting.models import ReplayConfig, ReplayDataset, ReplayResult
from alphamosaic.backtesting.replay import PaperReplayEngine, validate_dataset
from alphamosaic.backtesting.selection import FILING_SELECTORS, SELECTORS
from alphamosaic.backtesting.strategies import StrategyRegistry
from alphamosaic.core.contracts import DataQuality, HistoricalBar
from alphamosaic.evaluation.analytics import benchmark_metrics, returns_metrics
from alphamosaic.evaluation.consistency import paired_consistency


def returns_of(result: ReplayResult) -> pd.Series:
    nav = pd.Series([result.config.initial_cash, *[p.nav for p in result.equity]], dtype=float)
    return pd.Series(
        nav.pct_change(fill_method=None).iloc[1:].to_numpy(),
        index=pd.to_datetime([p.session for p in result.equity]),
    )


def _reference(
    result: ReplayResult,
    symbol: str,
    bars: list[HistoricalBar],
    cutoff: datetime | None,
) -> tuple[str, np.ndarray | None]:
    """Compare initial cash with a reference entered at the same window's first open."""
    if cutoff is not None and cutoff.utcoffset() is None:
        raise ValueError("aware benchmark cutoff required")
    if result.dataset_cutoff is not None:
        cutoff = min(cutoff, result.dataset_cutoff) if cutoff else result.dataset_cutoff
    sessions = [p.session for p in result.equity]
    if not sessions or not bars:
        return "BLOCKED_MISSING_OR_DUPLICATE_HISTORY", None
    window = [bar for bar in bars if sessions[0] <= bar.session <= sessions[-1]]
    if len({bar.session for bar in window}) != len(window):
        return "BLOCKED_MISSING_OR_DUPLICATE_HISTORY", None
    if [bar.session for bar in window] != sessions:
        return "BLOCKED_UNALIGNED_HISTORY", None
    if any(
        bar.known_at < bar.observed_at or (cutoff is not None and bar.known_at > cutoff)
        for bar in window
    ):
        return "BLOCKED_BENCHMARK_CUTOFF", None
    if any(
        bar.data_quality in {DataQuality.MISSING, DataQuality.MODEL_INFERENCE}
        or (bar.data_quality == DataQuality.FIXTURE) != (result.acceptance == "FIXTURE")
        for bar in window
    ):
        return "BLOCKED_EVIDENCE_CLASS_MISMATCH", None
    if (
        len({bar.symbol for bar in window}) != 1
        or (result.acceptance != "FIXTURE" and window[0].symbol != symbol)
        or any(bar.currency != "USD" for bar in window)
    ):
        return "BLOCKED_BENCHMARK_IDENTITY", None
    policies = set(result.adjustment_policies.values()) | {bar.adjustment_policy for bar in window}
    if len(policies) != 1 or "NOT_APPLICABLE" in policies:
        return "BLOCKED_RETURN_BASIS_MISMATCH", None
    if result.dividend_entitlements or any(":DIVIDEND:" in item for item in result.applied_actions):
        return "BLOCKED_PRICE_BENCHMARK_FOR_DIVIDEND_REPLAY", None
    if any(not math.isfinite(x) or x <= 0 for bar in window for x in (bar.open, bar.close)):
        return "BLOCKED_INVALID_BENCHMARK_PRICE", None
    prices = np.array([window[0].open, *[bar.close for bar in window]], dtype=float)
    status = {
        "TOTAL_RETURN": "TOTAL_RETURN_DIAGNOSTIC",
        "UNKNOWN": "UNKNOWN_ADJUSTMENT_PRICE_DIAGNOSTIC",
    }.get(window[0].adjustment_policy, "PRICE_RETURN_DIAGNOSTIC_NOT_TOTAL_RETURN")
    return status, prices[1:] / prices[:-1] - 1


def _relative_metrics(
    returns: np.ndarray, reference: np.ndarray, net: float | None
) -> dict[str, float | None]:
    values = returns_metrics(reference)
    values.update(benchmark_metrics(returns, reference))
    ref_return = values["return"]
    values["excess_return"] = (
        net - ref_return if net is not None and ref_return is not None else None
    )
    return values


def _costs(result: ReplayResult) -> dict[str, float]:
    return {
        "fees_usd": result.fees,
        "slippage_cost_usd": result.slippage_cost,
        "spread_cost_usd": result.spread_cost,
        "total_execution_cost_usd": result.fees + result.slippage_cost + result.spread_cost,
    }


def summarize(
    result: ReplayResult,
    benchmarks: dict[str, list[HistoricalBar]],
    seed: int = 42,
    *,
    cutoff: datetime | None = None,
) -> dict[str, Any]:
    returns = returns_of(result).to_numpy(dtype=float)
    metrics = returns_metrics(returns)
    comparisons: dict[str, dict[str, float | None]] = {}
    comparisons_status: dict[str, str] = {}
    uncertainty: dict[str, Any] = {}
    for symbol, bars in benchmarks.items():
        comparisons_status[symbol], reference = _reference(result, symbol, bars, cutoff)
        if reference is None:
            continue
        comparisons[symbol] = _relative_metrics(returns, reference, metrics["return"])
        excess = returns - reference
        if len(excess) >= 20:
            rng = np.random.default_rng(seed)
            blocks = 5
            count = len(excess)
            starts = rng.integers(0, count, size=(500, (count + blocks - 1) // blocks))
            indices = (starts[..., None] + np.arange(blocks)) % count
            samples = excess[indices.reshape(500, -1)[:, :count]].mean(axis=1)
            uncertainty[symbol] = {
                "mean_daily_excess_95pct_block_bootstrap": [
                    float(v) for v in np.quantile(samples, [0.025, 0.975])
                ],
                "seed": seed,
                "block_sessions": blocks,
                "resamples": 500,
                "interpretation": "Historical uncertainty diagnostic, no return probability",
            }
    return {
        "analytics": "alphamosaic-native",
        "benchmark_method": "Frictionless first open to last close, same sessions as net paper NAV",
        "metrics": metrics,
        "regimes": regime_analysis(result, benchmarks["SPY"])
        if "SPY" in comparisons
        else {"status": "BLOCKED", "reason": "MISSING_VALID_SPY"},
        "benchmarks": comparisons,
        "benchmark_status": comparisons_status,
        "uncertainty": uncertainty,
        "observations": len(returns),
        "fill_count": len(result.fills),
        "turnover": result.turnover,
        **_costs(result),
        "execution_status": "FILLED" if result.fills else "NO_TRADES",
        "net_return_after_costs": metrics["return"],
    }


def walk_forward(
    data: ReplayDataset,
    config: ReplayConfig,
    strategy: str = "momentum",
    train_sessions: int = 126,
    test_sessions: int = 63,
    *,
    benchmarks: dict[str, list[HistoricalBar]] | None = None,
) -> dict[str, Any]:
    validate_dataset(data)
    if strategy in SELECTORS and train_sessions < 126:
        raise ValueError("stock selection requires 126 trailing sessions")
    if train_sessions < config.lookback + 1 or test_sessions < 10:
        raise ValueError("train must cover lookback; test >=10 sessions")
    sessions = [b.session for b in next(iter(data.bars.values()))]
    if len(sessions) < train_sessions + test_sessions:
        return {"status": "BLOCKED", "reason": "INSUFFICIENT_OOS_SAMPLE", "folds": []}
    engine = PaperReplayEngine()
    implementation = StrategyRegistry().get(strategy)
    in_sample = engine.run(data, implementation, strategy, config, end=sessions[train_sessions - 1])
    benchmarks = benchmarks or {}
    folds: list[dict[str, Any]] = []
    pooled: list[float] = []
    reference_windows: dict[str, list[np.ndarray]] = {symbol: [] for symbol in benchmarks}
    passive = StrategyRegistry().get("buy_and_hold")
    passive_returns: list[float] = []
    passive_path: list[float] = []
    # Avoid an alphabetical subset, or a different first trading day for
    # completed-week signals. Report the reason instead of a spurious delta.
    passive_status = (
        "POSITION_LIMIT" if len(data.bars) > config.max_positions
        else "WEEKLY_SCHEDULE" if config.decision_frequency != "DAILY"
        else "COMPUTED"
    )
    for index in range(train_sessions, len(sessions) - test_sessions + 1, test_sessions):
        # Fixed predeclared signal. Training is warmup only; no optimization on holdout.
        fold_data = data.model_copy(
            update={
                "bars": {
                    s: b[index - train_sessions : index + test_sessions]
                    for s, b in data.bars.items()
                },
                "actions": [
                    a
                    for a in data.actions
                    if sessions[index - train_sessions]
                    <= a.effective_date
                    <= sessions[index + test_sessions - 1]
                ],
                "opening_evidence": [
                    item
                    for item in data.opening_evidence
                    if sessions[index - train_sessions]
                    <= item.session
                    <= sessions[index + test_sessions - 1]
                ],
            }
        )
        result = engine.run(
            fold_data,
            implementation,
            strategy,
            config,
            start=sessions[index],
            end=sessions[index + test_sessions - 1],
        )
        returns = returns_of(result).to_numpy(dtype=float)
        pooled.extend(returns.tolist())
        if passive_status == "COMPUTED":
            control = result if strategy == "buy_and_hold" else engine.run(
                fold_data, passive, "buy_and_hold", config,
                start=sessions[index], end=sessions[index + test_sessions - 1],
            )
            if {fill.symbol for fill in control.fills} != set(data.bars):
                passive_status = "INCOMPLETE_HOLDINGS"
            else:
                control_daily = returns_of(control).to_numpy(dtype=float)
                value = returns_metrics(control_daily)["return"]
                if value is None:
                    passive_status = "NONFINITE_CONTROL"
                else:
                    passive_returns.append(value)
                    passive_path.extend(control_daily.tolist())
        metrics = returns_metrics(returns)
        comparisons = {}
        statuses = {}
        for symbol, bars in benchmarks.items():
            status, reference = _reference(result, symbol, bars, data.cutoff)
            statuses[symbol] = status
            if reference is not None:
                comparisons[symbol] = _relative_metrics(returns, reference, metrics["return"])
                reference_windows[symbol].append(reference)
        folds.append(
            {
                "train_start": str(sessions[index - train_sessions]),
                "train_end": str(sessions[index - 1]),
                "test_start": str(sessions[index]),
                "test_end": str(sessions[index + test_sessions - 1]),
                "metrics": metrics,
                "benchmarks": comparisons,
                "benchmark_status": statuses,
                **_costs(result),
                "observations": len(returns),
                "fills": len(result.fills),
            }
        )
    pooled_metrics = returns_metrics(pooled)
    active_returns = [fold["metrics"]["return"] for fold in folds]
    traded = any(fold["fills"] for fold in folds)
    control_view: dict[str, Any] = {"status": passive_status, "strategy": "buy_and_hold"}
    if passive_status == "COMPUTED":
        passive_net = returns_metrics(passive_path)["return"]
        if passive_net is None:
            raise ValueError("invalid compounded control")
        net = pooled_metrics["return"]
        control_view.update(
            pooled_return=passive_net,
            strategy_minus_passive=net - passive_net if net is not None else None,
            fold_returns=passive_returns,
            consistency=paired_consistency(active_returns, passive_returns, test_sessions, traded=traded),
        )
    return {
        "status": "COMPUTED",
        "in_sample": {
            "start": str(sessions[0]),
            "end": str(sessions[train_sessions - 1]),
            "observations": train_sessions,
            "metrics": returns_metrics(returns_of(in_sample).to_numpy(dtype=float)),
            "fills": len(in_sample.fills),
            **_costs(in_sample),
        },
        "folds": folds,
        "observations": len(pooled),
        "unscored_trailing_sessions": len(sessions) - train_sessions - len(pooled),
        "pooled_metrics": pooled_metrics,
        "pooled_benchmarks": {
            symbol: _relative_metrics(
                np.array(pooled), np.concatenate(windows), pooled_metrics["return"]
            )
            for symbol, windows in reference_windows.items()
            if len(windows) == len(folds)
        },
        "same_universe_control": control_view,
        "benchmark_consistency": {
            symbol: paired_consistency(
                active_returns,
                [fold["benchmarks"].get(symbol, {}).get("return") for fold in folds],
                test_sessions, traded=traded,
            )
            for symbol in benchmarks
        },
        "benchmark_folds_covered": {
            symbol: len(windows) for symbol, windows in reference_windows.items()
        },
        "folds_with_fills": sum(fold["fills"] > 0 for fold in folds),
        "limitations": [
            "Each fold starts fresh cash; pooled returns describe reset fold experiments",
            "Passive control uses the same buy-and-hold execution limits, costs and reset dates",
            "63-session screen: 20+ windows, 75% wins, 0.5pp mean excess, positive lower bound and compound lead",
            "95% mean interval: circular four-window blocks, 5000 draws, seed 42, no multiple-testing adjustment",
            "Benchmarks reset at each first test open without costs. In-sample includes signal warmup",
            "Only complete predeclared test windows are pooled",
            "Predeclared parameters, no best strategy chosen",
            "Historical OOS is not forward performance",
        ],
    }


def parameter_sensitivity(
    data: ReplayDataset,
    config: ReplayConfig,
    strategy: str = "momentum",
    lookbacks: tuple[int, ...] = (42, 63, 126),
    start: date | None = None,
    end: date | None = None,
) -> dict[str, Any]:
    """Run a fixed parameter grid without selecting a best result.

    This is a robustness diagnostic. The grid is declared by the caller, each
    case is an independent replay, and the output deliberately contains no
    ranking or promotion decision.
    """
    validate_dataset(data)
    if (
        config.decision_frequency != "DAILY"
        or config.weekly_feature_policy != "LEGACY_REJECT_RAW_ACTIONS"
    ):
        raise ValueError("parameter sensitivity requires the default DAILY feature policy")
    if strategy.startswith("weekly_"):
        raise ValueError("parameter sensitivity requires a registered daily strategy")
    if not lookbacks or len(lookbacks) > 8 or len(set(lookbacks)) != len(lookbacks):
        raise ValueError("parameter sensitivity grid must contain unique lookbacks")
    if any(not isinstance(value, int) or isinstance(value, bool) for value in lookbacks):
        raise ValueError("lookbacks must be integer session counts")
    if any(value < 20 or value > 252 for value in lookbacks):
        raise ValueError("lookbacks must be between 20 and 252 sessions")
    engine = PaperReplayEngine()
    cases: list[dict[str, Any]] = []
    ordered_lookbacks = tuple(sorted(lookbacks))
    for lookback in ordered_lookbacks:
        strategy_impl = StrategyRegistry().get(strategy)
        case_config = ReplayConfig.model_validate(
            {**config.model_dump(), "lookback": lookback, "decision_frequency": "DAILY"}
        )
        try:
            replay = engine.run(data, strategy_impl, strategy, case_config, start, end)
        except ValueError as exc:
            cases.append({"lookback": lookback, "status": "FAILED", "error": str(exc)[:500]})
            continue
        returns = returns_of(replay)
        flat_nav = bool(replay.equity) and all(
            math.isclose(point.nav, replay.equity[0].nav, rel_tol=0.0, abs_tol=1e-12)
            for point in replay.equity
        )
        execution_status = "NO_TRADES" if not replay.fills else "FLAT_NAV" if flat_nav else "FILLED"
        warnings = []
        if not replay.fills:
            warnings.append(
                "NO_TRADES_OR_FLAT_NAV: arithmetic result is not evidence of executable robustness"
            )
        elif flat_nav:
            warnings.append("FLAT_NAV: no observed economic movement in this replay")
        cases.append(
            {
                "lookback": lookback,
                "status": "COMPUTED",
                "metrics": returns_metrics(returns.to_numpy(dtype=float)),
                "observations": len(returns),
                "fills": len(replay.fills),
                "turnover": replay.turnover,
                "fees_usd": replay.fees,
                "slippage_cost_usd": replay.slippage_cost,
                "execution_status": execution_status,
                "period": {
                    "start": replay.equity[0].session.isoformat() if replay.equity else None,
                    "end": replay.equity[-1].session.isoformat() if replay.equity else None,
                },
                "warnings": warnings,
            }
        )
    computed_cases = sum(case["status"] == "COMPUTED" for case in cases)
    failed_cases = sum(case["status"] == "FAILED" for case in cases)
    return {
        "status": "COMPUTED"
        if computed_cases and not failed_cases
        else "PARTIAL"
        if computed_cases
        else "FAILED",
        "strategy": strategy,
        "grid": [{"lookback": value} for value in ordered_lookbacks],
        "cases": cases,
        "trial_count": len(cases),
        "computed_cases": computed_cases,
        "failed_cases": failed_cases,
        "selection": "NONE",
        "limitations": [
            "Predeclared parameter cases are independent diagnostics; no case is promoted",
            "Historical sensitivity does not establish prospective stability or return probability",
            "The grid is not a substitute for a qualified point-in-time dataset",
        ],
    }


def regime_analysis(result: ReplayResult, benchmark: list[HistoricalBar]) -> dict[str, Any]:
    if len(benchmark) < 61:
        return {"status": "BLOCKED", "reason": "MISSING_BENCHMARK_REGIME_HISTORY"}
    _, reference = _reference(result, "SPY", benchmark, result.dataset_cutoff)
    if reference is None:
        return {"status": "BLOCKED", "reason": "INVALID_BENCHMARK_REGIME_HISTORY"}
    returns = returns_of(result)
    by_date = {bar.session: bar.close for bar in benchmark}
    series = pd.Series([by_date[point.session] for point in result.equity], index=returns.index)
    average = pd.Series(series.rolling(60).mean(), index=returns.index)
    # Comparing a price with NaN yields False, which would incorrectly classify warmup as OTHER.
    regime = (series > average).astype("boolean").where(average.notna()).shift(1)
    return {
        "status": "COMPUTED" if regime.notna().any() else "INSUFFICIENT_HISTORY",
        "warmup_excluded": int(regime.isna().sum()),
        "definition": "Prior close vs prior SMA60; missing warmup excluded",
        "regimes": {
            label: {
                "observations": int(mask.sum()),
                "metrics": returns_metrics(returns.loc[mask].to_numpy(dtype=float))
                if mask.sum() >= 2
                else None,
            }
            for label, mask in {"UPTREND": regime == True, "OTHER": regime == False}.items()  # noqa: E712
        },
    }


def experiment(
    data: ReplayDataset, benchmarks: dict[str, list[HistoricalBar]], config: ReplayConfig
) -> dict[str, Any]:
    registry, engine = StrategyRegistry(), PaperReplayEngine()
    config = ReplayConfig.model_validate(config.model_dump())
    daily_config = config.model_copy(update={"decision_frequency": "DAILY"})
    results: dict[str, Any] = {}
    replays: dict[str, ReplayResult] = {}
    requirements = {
        "quality": "quality",
        "value": "value",
        "ai_rating": "ai_rating",
        "signal_consensus": "consensus",
    }
    for item in registry.list():
        name = item["name"]
        if name in FILING_SELECTORS and len({f.symbol for f in data.annual_filings}) < 2:
            results[name] = {"status": "BLOCKED", "reason": "NEED_TWO_DATED_10K_HISTORIES"}
            continue
        required = requirements.get(name)
        if required and not any(
            s.metric == required
            and s.pit_verified
            and s.license_scope != "NOT_VERIFIED"
            and s.data_quality in {"REAL", "HISTORICAL", "FIXTURE"}
            for s in data.signals
        ):
            results[name] = {
                "status": "BLOCKED",
                "reason": "MISSING_LICENSED_VERIFIED_PIT_SIGNAL_SERIES",
            }
            continue
        strategy_config = config.model_copy(
            update={"decision_frequency": "WEEKLY" if name.startswith("weekly_") else "DAILY"}
        )
        try:
            replay = engine.run(data, registry.get(name), name, strategy_config)
        except ValueError as exc:
            if not name.startswith("weekly_"):
                raise
            results[name] = {
                "status": "BLOCKED",
                "reason": str(exc),
                "decision_frequency": "WEEKLY",
            }
            continue
        if name in SELECTORS and not replay.fills:
            results[name] = {"status": "BLOCKED", "reason": "NO_EXECUTED_SELECTION"}
            continue
        replays[name] = replay
        results[name] = {
            "status": "COMPUTED",
            "acceptance": replay.acceptance,
            "decision_frequency": strategy_config.decision_frequency,
            **summarize(replay, benchmarks, config.seed),
        }
    momentum = replays["momentum"]
    sensitivity = []
    for slippage in (0, 5, 20):
        costs = ReplayConfig.model_validate({**daily_config.model_dump(), "slippage_bps": slippage})
        replay = engine.run(data, registry.get("momentum"), "momentum", costs)
        sensitivity.append({"slippage_bps": slippage, **summarize(replay, benchmarks, config.seed)})
    ablated = engine.run(data, registry.get("multi_factor", "trend"), "multi_factor", daily_config)
    summary = summarize(momentum, benchmarks, config.seed)
    equal_weight = engine.run(data, registry.get("buy_and_hold"), "buy_and_hold", daily_config)
    parameter_grid = parameter_sensitivity(data, daily_config, "momentum")
    walk_forward_result = walk_forward(data, daily_config, benchmarks=benchmarks)
    trial_components = {
        "strategy_cases": len(results),
        "slippage_cases": len(sensitivity),
        "parameter_cases": parameter_grid["trial_count"],
        "ablation_cases": 1,
        "reference_cases": 1,
        "walk_forward_folds": len(walk_forward_result.get("folds", [])),
    }
    return {
        "status": "COMPUTED",
        "alpha_status": "INSUFFICIENT_EVIDENCE_NO_DEMONSTRATED_ALPHA",
        "engine": engine.name,
        "analytics": "alphamosaic-native",
        "acceptance": momentum.acceptance,
        "strategies": results,
        "walk_forward": walk_forward_result,
        "slippage_sensitivity": sensitivity,
        "parameter_sensitivity": parameter_grid,
        "ablation": {
            "removed_signal": "trend",
            "full": results["multi_factor"],
            "without_trend": summarize(ablated, benchmarks, config.seed),
        },
        "regimes": regime_analysis(momentum, benchmarks.get("SPY", [])),
        "survivorship": "VERIFIED"
        if data.historical_universe_verified
        else "NOT_VERIFIED_FIXED_CURRENT_UNIVERSE",
        "look_ahead": "STRICT_PIT_ENFORCED"
        if data.mode == "STRICT_PIT"
        else "CAUSAL_PRICE_CALCULATION_ONLY_REVISED_DATA_NOT_PIT",
        "overfitting": {
            "selection": "PREDECLARED_NO_OPTIMIZATION",
            "trials_reported": sum(trial_components.values()),
            "trial_components": trial_components,
            "correction": "NOT_ESTIMATED_NO_SIGNIFICANCE_CLAIM",
            "seed": config.seed,
        },
        "summary": summary,
        "replay": momentum.model_dump(mode="json"),
        "equal_weight_reference": summarize(equal_weight, benchmarks, config.seed),
        "limitations": momentum.diagnostics
        + [
            "Not real-account returns; no strategy automatically promoted",
            "No spread, borrow, impact, delisting or currency model beyond explicit daily assumptions",
        ],
    }
