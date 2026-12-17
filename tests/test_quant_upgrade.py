"""Independent checks of the research candidate, evidence and timing boundaries."""

import json
from datetime import timedelta

import numpy as np
import pytest
from test_backtesting import dataset, replay

from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.backtesting.tilts import diversified_weights, multi_factor_weights
from alphamosaic.evaluation.consistency import paired_consistency
from alphamosaic.evaluation.validation import walk_forward


def test_rank_math_and_old_baseline_preserved():
    # A wins prior trend, loses reversal, ties risk. C wins reversal,
    # loses trend, loses risk. A and B tie for first.
    prices = {
        "A": [100.0] + [110.0] * 58 + [111.0] * 5,
        "B": [100.0] + [105.0] * 63,
        "C": [100.0] * 59 + [99.0] * 5,
    }
    cfg = ReplayConfig()
    # A: (2-2+1)/9. B: (0+0+1)/9. C: (-2+2-2)/9.
    expected = {"A": 19 / 54, "B": 19 / 54, "C": 16 / 54}
    assert diversified_weights(prices, cfg) == pytest.approx(expected)
    assert diversified_weights(dict(reversed(prices.items())), cfg) == pytest.approx(expected)
    # Old strategy excludes C. Rank sums A = 2+2+1, B = 1+1+2.
    assert multi_factor_weights(prices, cfg) == pytest.approx({"A": 5 / 9, "B": 4 / 9})
    assert multi_factor_weights(prices, cfg, "trend") == pytest.approx({"A": 0.5, "B": 0.5})
    assert diversified_weights({"A": [100.0] * 64, "B": [50.0] * 64}, cfg) == {"A": 0.5, "B": 0.5}
    assert diversified_weights({}, cfg) == {}
    assert diversified_weights({"A": [10.0], "B": []}, cfg) == {}
    assert diversified_weights({"A": [100.0], "B": [90.0]}, ReplayConfig(max_positions=1)) == {}
    assert diversified_weights(
        {"A": [100.0], "B": [90.0]}, ReplayConfig(min_cash_buffer=0.4)
    ) == pytest.approx({"A": 0.3, "B": 0.3})


@pytest.mark.parametrize("n", [1, 2, 3, 7, 10, 16])
@pytest.mark.parametrize("lookback", [20, 63, 252])
def test_budget_limits_and_scale(n, lookback):
    rng = np.random.default_rng(314)
    prices = {
        str(i): np.exp(rng.normal(size=lookback + 1).cumsum() * 0.01).tolist() for i in range(n)
    }
    config = ReplayConfig(lookback=lookback)
    weights = diversified_weights(prices, config)
    assert len(weights) == min(n, config.max_positions)
    assert sum(weights.values()) == pytest.approx(1.0)
    assert max(weights.values()) <= 1.5 / len(weights)
    caps = ReplayConfig(
        lookback=lookback, max_positions=4, max_single_weight=0.21, min_cash_buffer=0.35
    )
    limited = diversified_weights(prices, caps)
    assert len(limited) <= 4 and max(limited.values()) <= 0.21
    assert sum(limited.values()) <= 0.65 + 1e-10
    assert (
        diversified_weights({k: [v * 2 for v in vs] for k, vs in prices.items()}, config) == weights
    )


def test_candidate_causality_and_explicit_pit_boundary():
    data = dataset(230)
    result = replay(data, "diversified_tilt")
    altered = data.model_copy(deep=True)
    end = 110
    for i, row in enumerate(altered.bars["BBB"]):
        if i >= end:
            altered.bars["BBB"][i] = row.model_copy(
                update={k: getattr(row, k) * 2 for k in ("open", "high", "low", "close")}
            )
    changed = replay(altered, "diversified_tilt")
    assert result.equity[:end] == changed.equity[:end]
    assert result.signals[:5] == changed.signals[:5]
    assert result.signals != changed.signals
    assert result.fills[0].filled_at is not None
    assert result.fills[0].filled_at > result.signals[0].generated_at
    assert {fill.symbol for fill in result.fills} == {"AAA", "BBB"}
    assert all(p.cash >= 0 for p in result.equity)
    assert (
        result.acceptance == "FIXTURE" and not result.validated_alpha and not result.broker_enabled
    )
    altered.bars["AAA"][15] = data.bars["AAA"][15].model_copy(
        update={"known_at": data.cutoff + timedelta(seconds=1)}
    )
    with pytest.raises(ValueError, match="future information"):
        replay(altered, "diversified_tilt")


def test_paired_bootstrap_missing_ties_small_samples_and_no_trades():
    assert paired_consistency([0.01, None], [0.0, 0.0], 63) == {
        "status": "INCOMPLETE_PAIRS",
        "windows": 2,
        "covered": 1,
    }
    assert paired_consistency([np.nan], [0.0], 63)["status"] == "INCOMPLETE_PAIRS"
    with pytest.raises(ValueError):
        paired_consistency([1.0], [], 63)
    small = paired_consistency([0.2, 0.0, -0.1], [0.0, 0.0, -0.1], 63)
    assert small["wins"] == 1 and small["ties"] == 2 and small["mean_excess_block_ci95"] is None
    assert small["status"] == "INSUFFICIENT_WINDOWS"
    assert paired_consistency([0.0] * 20, [-0.1] * 20, 63, traded=False)["status"] == "NO_TRADES"
    assert (
        paired_consistency([0.05] * 20, [0.0] * 20, 21)["status"]
        == "NON_QUARTERLY_DESCRIPTIVE_ONLY"
    )
    strong = paired_consistency([0.02] * 20, [0.0] * 20, 63)
    assert strong["status"] == "HISTORICAL_SCREEN_ONLY"
    assert strong["mean_excess_block_ci95"] == pytest.approx([0.02, 0.02])
    for path in ([0.001] * 20, [0.02] * 14 + [0.0] * 6, [0.06] * 19 + [-1.0]):
        x = paired_consistency(path, [0.0] * 20, 63)
        assert x["status"] == "BELOW_TARGET"
        assert x == paired_consistency(path, [0.0] * 20, 63)
        json.dumps(x, allow_nan=False)


def test_same_universe_control_and_missing_reference():
    data = dataset()
    cfg = ReplayConfig(spread_bps=7)
    comparison = walk_forward(
        data, cfg, "diversified_tilt", benchmarks={"SPY": data.bars["AAA"][:-10]}
    )
    passive = walk_forward(data, cfg, "buy_and_hold")
    control = comparison["same_universe_control"]
    assert comparison["benchmark_consistency"]["SPY"] == {
        "status": "INCOMPLETE_PAIRS",
        "windows": 2,
        "covered": 1,
    }
    assert control["pooled_return"] == pytest.approx(passive["pooled_metrics"]["return"])
    assert control["strategy_minus_passive"] == pytest.approx(
        comparison["pooled_metrics"]["return"] - passive["pooled_metrics"]["return"]
    )
    assert control["fold_returns"] == [f["metrics"]["return"] for f in passive["folds"]]
    assert passive["same_universe_control"]["consistency"]["ties"] == 2
    assert passive["same_universe_control"]["strategy_minus_passive"] == 0
    assert (
        walk_forward(data, ReplayConfig(max_positions=1))["same_universe_control"]["status"]
        == "POSITION_LIMIT"
    )
    blocked = walk_forward(
        dataset(volume=0), cfg, "diversified_tilt", benchmarks={"SPY": data.bars["BBB"]}
    )
    assert blocked["same_universe_control"]["status"] == "INCOMPLETE_HOLDINGS"
    assert blocked["benchmark_consistency"]["SPY"]["status"] == "NO_TRADES"


def test_nav_simulation_drift_fees_and_signal_lag(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from scripts.quant_study import simulate, targets, windows

    panel = np.zeros((68, 2))
    panel[65, 0] = 0.5
    panel[66, 1] = 0.2
    net, turnover = simulate(panel, ["A", "B"], 65, "buy_and_hold", 15)
    assert turnover == pytest.approx(1 / 1.0015)
    assert np.prod(1 + net) == pytest.approx((1.5 + 1.2) / 2 / 1.0015)
    before = simulate(panel, ["A", "B"], 65, "diversified_tilt", 15)
    # A jump at the execution close cannot inform the previous close's decision.
    panel[64, 0] = 0.7
    after = simulate(panel, ["A", "B"], 65, "diversified_tilt", 15)
    np.testing.assert_allclose(before[0], after[0])
    assert before[1] == after[1]
    panel[64, 1] = np.nan
    with pytest.raises(ValueError):
        simulate(panel, ["A", "B"], 65, "equal_weight", 15)
    assert windows(np.array([0.01] * 126 + [0.99])) == pytest.approx([1.01**63 - 1] * 2)
    with pytest.raises(ValueError):
        targets("style_mix", np.ones((64, 2)), ["A", "B"])


async def test_scenario_cli_and_mcp_share_verified_report(tmp_path, monkeypatch):
    import exchange_calendars as xcals
    from test_agent_profile import call, connection
    from test_study_workflow import CountingHistory
    from typer.testing import CliRunner

    from alphamosaic.cli.app import app
    from alphamosaic.core.agent_evidence import MAX_EVIDENCE_BYTES
    from alphamosaic.core.service import ApplicationService
    from alphamosaic.mcp.server import create_server

    provider = CountingHistory()
    sessions = xcals.get_calendar("XNYS").sessions_in_range(
        (provider.now - timedelta(days=800)).date(), provider.sessions[-1]
    )
    provider.sessions = [s.date() for s in sessions[-502:]]
    service = ApplicationService(tmp_path, provider)
    study = service.study(["AAA", "BBB"])
    run_id = study["run_id"]
    monkeypatch.setenv("ALPHAMOSAIC_HOME", str(tmp_path))
    runner = CliRunner()
    args = ["study-scenario", run_id, "--strategy", "diversified_tilt"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    scenario = json.loads(result.stdout)
    assert not scenario["broker_enabled"] and scenario["alpha_status"] == "NO_DEMONSTRATED_ALPHA"
    assert not scenario["paired_folds_truncated"] and len(scenario["paired_fold_returns"]) == 5
    for key in ("baseline", "scenario"):
        walk = scenario[key]["walk_forward"]
        assert walk["same_universe_control"]["status"] == "COMPUTED"
        assert walk["benchmark_consistency"]["SPY"]["status"] == "INSUFFICIENT_WINDOWS"
    async with connection(create_server(service, profile="agent")) as client:
        case = await call(client, "research_scenario", run_id=run_id, strategy="diversified_tilt")
        view = await call(client, "research_evidence", run_id=run_id, section="strategy")
    assert case == scenario
    assert (
        view["walk_forward"]["benchmark_consistency"]
        == scenario["baseline"]["walk_forward"]["benchmark_consistency"]
    )
    assert len(json.dumps(case, separators=(",", ":")).encode()) <= MAX_EVIDENCE_BYTES
    assert len(provider.calls) == 4
    assert runner.invoke(app, ["study-scenario", "../bad"]).exit_code != 0
    assert runner.invoke(app, args + ["--fee-bps", "-1"]).exit_code != 0
    report = service.store.root / run_id / "study.json"
    report.write_text("{}", encoding="utf-8")
    assert runner.invoke(app, args).exit_code != 0


def test_rank_tilt_rejects_bad_prices_even_during_warmup():
    for bad in (0.0, -1.0, np.nan, np.inf):
        with pytest.raises(ValueError):
            diversified_weights({"A": [bad]}, ReplayConfig())
    with pytest.raises(ValueError):
        diversified_weights({"A": [1e-300] + [1e300] * 63}, ReplayConfig())


def test_specialist_controls_are_research_only(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from scripts.quant_challengers import TRACK_TESTS, exploratory
    from scripts.quant_study import targets

    prices = np.exp(np.random.default_rng(3).normal(0, 0.01, (126, 6)).cumsum(axis=0))
    for method in TRACK_TESTS:
        w = exploratory(method, prices)
        assert w[0] == 0 and min(w) >= 0 and sum(w) == pytest.approx(1)
    mix = targets(
        "style_mix",
        prices,
        [f"{x} Hi{tag}" for tag in ("BM", "PRIOR", "BO") for x in ("SMALL", "BIG")],
    )
    assert mix[1::2].sum() == pytest.approx(0.8)
    assert mix[::2].sum() == pytest.approx(0.2)
    with pytest.raises(ValueError):
        exploratory("track", prices[:100])


def test_french_reader_does_not_mix_panels_or_fill_sentinels(tmp_path, monkeypatch):
    from pathlib import Path
    from zipfile import ZipFile

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from scripts.quant_panels import FRENCH, french

    def sample(rows):
        with ZipFile(tmp_path / (FRENCH["market"] + ".zip"), "w") as archive:
            archive.writestr("test.csv", "test\n,Mkt-RF,SMB,HML,RF\n" + rows + "\n\nnot a return\n")
        return french(tmp_path, "market")

    assert sample("20200102,1,2,3,0.1").iloc[0, 0] == pytest.approx(0.011)
    for rows in ["20200102,-99.99,0,0,0", "20200102,1,2,3,0\n20200102,1,2,3,0", "20200102,1,2,3,"]:
        with pytest.raises(ValueError):
            sample(rows)
