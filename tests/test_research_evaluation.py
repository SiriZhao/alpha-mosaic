"""Deterministic contract checks for native analytics, chronology and forward evidence."""

import json
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pytest
from test_backtesting import dataset, replay

from alphamosaic.backtesting.diagnostic import trend_diagnostic
from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.backtesting.replay import PaperReplayEngine
from alphamosaic.backtesting.strategies import StrategyRegistry
from alphamosaic.backtesting.weekly_strategy import WeeklyBaselineStrategy
from alphamosaic.core.contracts import (
    CompanyFundamentals,
    DataBatch,
    DataQuality,
    FinancialField,
    Status,
)
from alphamosaic.evaluation.validation import summarize, walk_forward
from alphamosaic.factors.engine import FactorEngine
from alphamosaic.portfolio.forward import ForwardPaperStore
from alphamosaic.portfolio.risk import assess_risk, portfolio_snapshot


def test_native_summary_includes_all_execution_costs_and_excludes_regime_warmup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "quantstats", None)
    data = dataset(120)
    result = replay(data, "buy_and_hold", spread_bps=12)
    summary = summarize(result, {"SPY": data.bars["AAA"]})
    assert summary["analytics"] == "alphamosaic-native"
    assert summary["metrics"]["return"] == pytest.approx(
        result.equity[-1].nav / result.config.initial_cash - 1
    )
    assert summary["total_execution_cost_usd"] == pytest.approx(
        sum(fill.spread_cost + fill.fee + fill.slippage_cost for fill in result.fills)
    )
    assert summary["spread_cost_usd"] > 0
    assert summary["regimes"]["warmup_excluded"] == 60
    assert summary["regimes"]["regimes"]["UPTREND"]["observations"] == 60
    assert summary["regimes"]["regimes"]["OTHER"]["observations"] == 0
    assert trend_diagnostic(data.bars["AAA"], {}).observations > 0
    json.dumps(summary, allow_nan=False)


def test_reference_starts_at_window_open_even_with_longer_history() -> None:
    data = dataset(90)
    bars = data.bars["AAA"]
    result = PaperReplayEngine().run(
        data,
        StrategyRegistry().get("buy_and_hold"),
        "buy_and_hold",
        ReplayConfig(),
        start=bars[20].session,
    )
    summary = summarize(result, {"SPY": bars})
    expected = bars[-1].close / bars[20].open - 1
    assert summary["benchmarks"]["SPY"]["return"] == pytest.approx(expected)
    assert summary["benchmarks"]["SPY"]["excess_return"] == pytest.approx(
        summary["metrics"]["return"] - expected
    )
    assert summary == summarize(result, {"SPY": bars[20:]})


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("currency", "CAD", "BLOCKED_BENCHMARK_IDENTITY"),
        ("data_quality", DataQuality.MODEL_INFERENCE, "BLOCKED_EVIDENCE_CLASS_MISMATCH"),
        ("data_quality", DataQuality.REAL, "BLOCKED_EVIDENCE_CLASS_MISMATCH"),
        ("adjustment_policy", "TOTAL_RETURN", "BLOCKED_RETURN_BASIS_MISMATCH"),
    ],
)
def test_one_invalid_reference_observation_blocks_only_that_comparison(
    field: str,
    value: str,
    reason: str,
) -> None:
    data = dataset(90)
    spy = data.bars["AAA"].copy()
    spy[30] = spy[30].model_copy(update={field: value})
    summary = summarize(replay(data), {"SPY": spy, "QQQM": data.bars["BBB"]})
    assert summary["benchmark_status"]["SPY"] == reason
    assert set(summary["benchmarks"]) == {"QQQM"}
    assert summary["regimes"]["status"] == "BLOCKED"


def test_future_reference_cannot_change_cutoff_or_regime_classification() -> None:
    data = dataset(80)
    result = replay(data)
    future = data.cutoff + timedelta(days=1)
    spy = data.bars["AAA"].copy()
    spy[-1] = spy[-1].model_copy(update={"known_at": future, "as_of": future})
    assert (
        summarize(result, {"SPY": spy}, cutoff=future)["benchmark_status"]["SPY"]
        == "BLOCKED_BENCHMARK_CUTOFF"
    )
    factors = FactorEngine().calculate(data.bars["BBB"], spy, research_cutoff=data.cutoff)
    assert factors["relative_strength_spy_63d"] is None and factors["market_regime"] is None
    with pytest.raises(ValueError, match="cutoff"):
        FactorEngine().calculate(spy, [], research_cutoff=data.cutoff)


def test_field_level_availability_and_symbol_are_respected() -> None:
    data = dataset(80)
    bars = data.bars["AAA"]
    fundamentals = CompanyFundamentals(
        **bars[-1].model_dump(exclude={"session", "open", "high", "low", "close", "volume"}),
        pe_ratio=20,
        return_on_equity=0.05,
        field_evidence={
            "pe_ratio": FinancialField(
                value=20,
                unit="ratio",
                period_end=bars[-1].session,
                known_at=data.cutoff + timedelta(hours=1),
                source_url="https://example.invalid",
                evidence_ids=["fixture"],
                definition="test",
            )
        },
    )
    values = FactorEngine().calculate(bars, [], fundamentals, research_cutoff=data.cutoff)
    assert values["quality_roe"] == 0.05
    assert values["value_earnings_yield"] is None
    other = FactorEngine().calculate(data.bars["BBB"], [], fundamentals)
    assert other["quality_roe"] is None


def test_walk_forward_reports_fully_aligned_resets_and_no_fitted_selection() -> None:
    data = dataset(260)
    source = data.bars["AAA"]
    incomplete = [*data.bars["BBB"][:200], *data.bars["BBB"][201:]]
    result = walk_forward(
        data, ReplayConfig(spread_bps=8), benchmarks={"SPY": source, "QQQM": incomplete}
    )
    first, second = result["folds"]
    assert result["in_sample"]["end"] < first["test_start"]
    assert first["test_end"] < second["test_start"]
    assert result["unscored_trailing_sessions"] == 8
    assert result["benchmark_folds_covered"] == {"SPY": 2, "QQQM": 1}
    assert set(result["pooled_benchmarks"]) == {"SPY"}
    assert result["pooled_benchmarks"]["SPY"]["return"] == pytest.approx(
        (source[188].close / source[126].open) * (source[251].close / source[189].open) - 1
    )
    assert result["pooled_metrics"]["return"] == pytest.approx(
        np.prod([1 + fold["metrics"]["return"] for fold in result["folds"]]) - 1
    )
    assert all(fold["spread_cost_usd"] > 0 for fold in result["folds"])
    assert second["benchmark_status"]["QQQM"] == "BLOCKED_UNALIGNED_HISTORY"
    json.dumps(result, allow_nan=False)


def test_forward_starts_only_after_issue_and_matches_benchmark_open(tmp_path: Path) -> None:
    data = dataset(15)
    bars, reference = data.bars["AAA"], data.bars["BBB"]
    store = ForwardPaperStore(tmp_path)
    store.freeze_signal(
        symbol="AAA",
        signal_id="late-issue",
        issued_at=bars[4].observed_at,
        as_of=bars[0].observed_at,
        price_reference=bars[0].close,
        benchmark="BBB",
        fees_assumption={"fee_bps": 10, "slippage_bps": 20},
        signal_direction="BULLISH",
    )
    # Later gaps are irrelevant to a fully observed 5-session window.
    outcome = store.evaluate("late-issue", bars[:10] + bars[11:], reference)[0]
    assert outcome["entry_session"] == str(bars[5].session)
    assert outcome["entry_price"] == pytest.approx(bars[5].open * 1.002)
    assert outcome["gross_return"] == pytest.approx(bars[9].close / bars[5].open - 1)
    assert outcome["benchmark_return"] == pytest.approx(reference[9].close / reference[5].open - 1)
    ratio = bars[9].close * 0.998 / (bars[5].open * 1.002)
    assert outcome["net_return"] == pytest.approx(ratio - 1 - (1 + ratio) * 0.001)
    assert outcome["data_quality"] == ["FIXTURE"]
    assert store.evaluate("late-issue", [bars[10]])[0] == outcome


def test_forward_rejected_input_does_not_poison_subsequent_observations(tmp_path: Path) -> None:
    bars = dataset(12).bars["AAA"]
    store = ForwardPaperStore(tmp_path)
    store.freeze_signal(
        symbol="AAA",
        signal_id="gap",
        issued_at=bars[0].observed_at,
        price_reference=bars[0].close,
        entry_conditions={"trigger_price": 95},
        signal_direction="BULLISH",
    )
    with pytest.raises(ValueError, match="evidence class"):
        store.evaluate(
            "gap", [bars[1], bars[2].model_copy(update={"data_quality": DataQuality.REAL})]
        )
    with pytest.raises(ValueError, match="observed USD"):
        store.evaluate(
            "gap", [bars[1].model_copy(update={"data_quality": DataQuality.MODEL_INFERENCE})]
        )
    result = store.evaluate("gap", bars)
    assert result[0]["entry_price"] == bars[1].open
    assert result[0]["qualified"] and not result[0]["broker_enabled"]


def test_multi_factor_scores_influence_weights_even_below_position_limit() -> None:
    data = dataset(90)
    # Both stocks appreciate, but BBB has weaker momentum/trend and noisier daily changes.
    for i, bar in enumerate(data.bars["BBB"]):
        price = 100 * (1.001**i) * (1.002 if i % 2 else 1)
        data.bars["BBB"][i] = bar.model_copy(
            update={
                "open": price,
                "high": price + 1,
                "low": price - 1,
                "close": price,
            }
        )
    registry = StrategyRegistry()
    decision = data.bars["AAA"][-1].known_at
    allocation = registry.get("multi_factor").allocation(data.bars, [], decision, ReplayConfig())
    assert allocation.weights == pytest.approx({"AAA": 2 / 3, "BBB": 1 / 3})
    # A genuine tie must not create an artificial alphabetical preference.
    tied = {
        "AAA": data.bars["AAA"],
        "BBB": [b.model_copy(update={"symbol": "BBB"}) for b in data.bars["AAA"]],
    }
    equal = registry.get("multi_factor").allocation(tied, [], decision, ReplayConfig())
    assert equal.weights == {"AAA": 0.5, "BBB": 0.5}


def test_portfolio_snapshot_reconciles_risk_and_never_drops_a_missing_holding() -> None:
    data = dataset(90)
    for symbol, bars in data.bars.items():
        for i, bar in enumerate(bars):
            price = 100 + (np.sin(i) if symbol == "AAA" else 3 * np.cos(i))
            bars[i] = bar.model_copy(
                update={
                    "open": price,
                    "high": price + 1,
                    "low": price - 1,
                    "close": price,
                }
            )
    inputs = {
        s: DataBatch(identity=data.identities[s], bars=bars, evidence=[], status=Status.OK)
        for s, bars in data.bars.items()
    }
    cutoff = data.bars["AAA"][-1].known_at
    result = portfolio_snapshot(inputs, cutoff)
    assert result["status"] == "COMPUTED"
    assert result["observations"] == 63
    assert sum(result["variance_contribution"].values()) == pytest.approx(1)
    assert result["variance_contribution"]["BBB"] > result["variance_contribution"]["AAA"]
    assert result["diversification_ratio"] > 1
    closes = np.array([[b.close for b in bars[-64:]] for bars in data.bars.values()])
    returns = np.diff(closes, axis=1) / closes[:, :-1]
    assert result["annualized_volatility"] == pytest.approx(
        returns.mean(axis=0).std(ddof=1) * np.sqrt(252)
    )
    assert result["worst_5_session_window"]["return"] == pytest.approx(
        (closes[:, 5:] / closes[:, :-5] - 1).mean(axis=0).min()
    )
    json.dumps(result, allow_nan=False)
    inputs["BBB"] = DataBatch(status=Status.TIMEOUT, evidence=[])
    blocked = portfolio_snapshot(inputs, cutoff)
    assert blocked["status"] == "BLOCKED" and "weights" not in blocked
    assert "TIMEOUT" in blocked["failures"]["BBB"]


def test_zero_variance_has_no_fabricated_correlation_or_risk_shares() -> None:
    data = dataset(90)
    bars = [
        bar.model_copy(update={"open": 100, "low": 99, "high": 101, "close": 100})
        for bar in data.bars["AAA"]
    ]
    batch = DataBatch(identity=data.identities["AAA"], bars=bars, status=Status.OK, evidence=[])
    result = portfolio_snapshot({"AAA": batch}, bars[-1].known_at)
    assert result["correlation"] == {"AAA": {"AAA": None}}
    assert result["variance_contribution"] == {"AAA": None}
    assert result["annualized_volatility"] == 0
    assert result["diversification_ratio"] is None
    risk = assess_risk(
        "AAA", {"volatility_63d": float("nan"), "liquidity_20d_usd": 1e7, "max_drawdown": 0}
    )
    assert not risk.review_allowed and "INVALID_RISK_INPUT" in risk.flags


def test_reconstructed_weekly_replay_preserves_real_availability_and_excludes_future_sessions() -> (
    None
):
    source = dataset(150)
    data = source.model_copy(
        update={
            "mode": "RECONSTRUCTED_DIAGNOSTIC",
            "bars": {
                symbol: [
                    bar.model_copy(
                        update={
                            "data_quality": DataQuality.HISTORICAL,
                            "known_at": source.cutoff,
                            "as_of": source.cutoff,
                            "pit_status": "RECONSTRUCTED",
                        }
                    )
                    for bar in rows
                ]
                for symbol, rows in source.bars.items()
            },
        }
    )
    strategy = WeeklyBaselineStrategy("weekly_momentum")
    cfg = ReplayConfig(decision_frequency="WEEKLY")
    split = data.bars["AAA"][110].session
    original = PaperReplayEngine().run(data, strategy, "weekly_momentum", cfg)
    assert original.fills and original.acceptance == "REAL_RECONSTRUCTED"
    assert "RECONSTRUCTED_WEEKLY_CLOSE_RETRIEVED_AFTER_DECISIONS_NOT_PIT" in original.diagnostics
    assert all(bar.known_at == data.cutoff for bar in data.bars["AAA"])
    # The normal historical-availability API still sees no observations on this old date.
    at = data.bars["AAA"][110].observed_at
    assert not strategy.allocation(data.bars, [], at, cfg).weights
    with pytest.raises(ValueError, match="certified PIT"):
        PaperReplayEngine().run(
            data.model_copy(update={"mode": "STRICT_PIT"}), strategy, "weekly_momentum", cfg
        )
    changed = data.model_copy(
        update={
            "bars": {
                symbol: [
                    bar
                    if bar.session <= split
                    else bar.model_copy(
                        update={
                            key: getattr(bar, key) * 0.5 for key in ("open", "low", "high", "close")
                        }
                    )
                    for bar in rows
                ]
                for symbol, rows in data.bars.items()
            }
        }
    )
    perturbed = PaperReplayEngine().run(changed, strategy, "weekly_momentum", cfg)
    assert [fill for fill in original.fills if fill.session <= split] == [
        fill for fill in perturbed.fills if fill.session <= split
    ]
    assert [s for s in original.signals if s.observation_at <= at] == [
        s for s in perturbed.signals if s.observation_at <= at
    ]
    assert original.signals != perturbed.signals
