"""Independent examples for continuous paired returns and acceptance rules."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import exchange_calendars as xcals
import numpy as np
import pandas as pd
import pytest

from alphamosaic.enhanced import statistics
from alphamosaic.enhanced.reference import HOLDOUT, PROTOCOL_ID, SPEC
from alphamosaic.enhanced.statistics import (
    analyze,
    assess,
    engineering_status,
    forward_status,
)


def _frame(count: int = 64) -> pd.DataFrame:
    calendar = xcals.get_calendar("XNYS")
    dates = calendar.sessions_in_range("2015-01-01", "2025-12-31")[:count]
    return pd.DataFrame({"SPY": np.zeros(count), "a": np.zeros(count)}, index=dates)


def test_compounding_and_drawdowns_include_opening_capital_and_tail():
    frame = _frame()
    frame.iloc[0] = [0.01, -0.20]
    frame.iloc[62] = [0, 0.20]
    frame.iloc[63] = [0.01, 0.50]
    result = analyze(frame)
    m = result["metrics"]["a"]
    assert m["total_return"] == pytest.approx(0.44)
    assert m["cagr"] == pytest.approx(1.44 ** (252 / 64) - 1)
    assert m["max_drawdown"] == pytest.approx(-0.20)
    assert m["relative_max_drawdown"] == pytest.approx(0.80 / 1.01 - 1)
    assert m["longest_underperformance_sessions"] == 63
    assert m["ongoing_underperformance_sessions"] == 0
    assert m["mean_window_excess"] == pytest.approx(-0.05)
    assert (m["wins"], m["windows"]) == (0, 1)
    assert m["full_window_excess"] == pytest.approx(-0.05)
    assert result["settings"]["tail_sessions"] == 1
    assert m["p_adjusted"] is m["cagr_ci95"] is m["ci95"] is None
    assert m["down_capture"] is None
    assert len(result["windows"]) == 2
    assert result["windows"][1]["return"] == pytest.approx(-0.04)
    json.dumps(result, allow_nan=False)


def test_tracking_error_and_nonoverlap():
    frame = _frame(505)
    frame["SPY"] = np.resize([-0.02, 0.01], 505)
    frame["a"] = frame["SPY"] / 2
    result = analyze(frame)
    a, spy = result["metrics"]["a"], result["metrics"]["SPY"]
    assert a["beta"] == pytest.approx(0.5)
    assert a["up_capture"] == pytest.approx(0.5)
    assert a["down_capture"] == pytest.approx(0.5)
    assert a["risk_matched_diagnostic"]["excess_cagr"] == pytest.approx(0.0)
    delta = frame["a"] - frame["SPY"]
    assert a["information_ratio"] == pytest.approx(delta.mean() / delta.std() * np.sqrt(252))
    assert a["tracking_error"] == pytest.approx(delta.std() * np.sqrt(252))
    assert spy["information_ratio"] is None
    windows = [w for w in result["windows"] if w["strategy"] == "a"]
    assert all(
        right["start"] > left["end"] for left, right in zip(windows[:-1], windows[1:], strict=True)
    )
    assert len(windows) == 8
    assert len(result["rolling"]) == (505 - 251) * 2
    assert result["settings"]["complete_years"] == [2015, 2016]
    assert len(result["annual"]) == 6
    reduced = analyze(frame.iloc[np.arange(len(frame)) != 10, :], detail=False)
    assert reduced["settings"]["complete_years"] == [2016]
    assert not reduced["settings"]["calendar_aligned"] and "rolling" not in reduced


def test_strict_ties_and_zero_te_are_not_wins_or_certification():
    result = analyze(_frame(1260))
    m = result["metrics"]["a"]
    assert m["wins"] == 0
    assert m["p_adjusted"] == 1
    assert m["cagr_ci95"] == [0, 0]
    assert m["information_ratio"] is m["beta"] is None
    card = assess(result, "a")
    assert card["status"] == "BELOW_TARGET"
    assert not card["gates"]["ci95_lower"]["passed"]
    assert "information_ratio" in card["reasons"]


def test_bootstrap_matches_direct_resampling_and_keeps_partial_tail():
    frame = _frame(63 * 21 + 4)
    daily = np.random.default_rng(1).normal(0.0, 0.005, (len(frame), 3))
    frame["SPY"], frame["a"], frame["b"] = daily.T
    n, draws = 21, 10_000
    result = analyze(frame, seed=18, detail=False)
    assert result == analyze(frame, seed=18, detail=False)
    observed = (daily[: 63 * n] + 1).reshape(n, 63, 3).prod(axis=1) - 1
    diff = observed[:, 1:] - observed[:, [0]]
    for block in (2, 4, 6):
        rng = np.random.default_rng([18, block])
        starts = rng.integers(n, size=(draws, int(np.ceil(n / block))))
        rows = ((starts[:, :, None] + np.arange(block)) % n).reshape(draws, -1)[:, :n]
        centered = diff - diff.mean(axis=0)
        null = centered[rows].mean(axis=1).max(axis=1)
        gap = diff[rows].mean(axis=1)
        settings = result["metrics"]["a"]["bootstrap"][str(block)]
        assert settings["ci95"] == pytest.approx(np.percentile(gap[:, 0], [2.5, 97.5]))
        expected = (1 + (null >= diff[:, 0].mean() - 1e-14).sum()) / (draws + 1)
        assert settings["p_adjusted"] == expected
        assert settings["p_adjusted"] >= settings["p_raw"] > 0
    revised = frame.copy()
    revised.iloc[-1, 1] += 0.2
    changed = analyze(revised, seed=18, detail=False)["metrics"]["a"]
    original = result["metrics"]["a"]
    assert changed["cagr_ci95"] != original["cagr_ci95"]
    assert changed["ci95"] == original["ci95"]
    assert changed["p_adjusted"] == original["p_adjusted"]
    extra = analyze(frame, family_size=42, seed=18, detail=False)["metrics"]["a"]
    assert extra["p_adjusted"] >= original["p_adjusted"]
    assert extra["p_adjusted"] >= min(1.0, original["bootstrap"]["4"]["p_raw"] * 42)


def test_historical_winner_never_becomes_locked_sample():
    frame = _frame(2766)
    rng = np.random.default_rng(10)
    frame["SPY"] = rng.normal(0.0002, 0.01, len(frame))
    frame["SPTR"] = frame["SPY"] + 0.00001
    frame["core_quality"] = frame["SPY"] + rng.normal(0.0006, 0.0002, len(frame))
    result = analyze(frame, benchmark="SPTR", family_size=42, detail=False)
    strategy = result["metrics"]["core_quality"]
    assert strategy["wins"] == 43
    stress = {
        "excess_30bp": 0.02,
        "excess_50bp": -0.03,
        "without_top_stock": 0.03,
        "phases": [strategy["excess_cagr"], -0.01, 0.01],
    }
    evidence = {
        "benchmark_status": "SP500_TOTAL_RETURN_USD",
        "sample": "INDEPENDENT_LOCKED",
        "data": "POINT_IN_TIME_VERIFIED",
        "execution": "NEXT_OPEN_VERIFIED",
        "unpriced_exits": 0,
    }
    card = assess(result, "core_quality", stress=stress, evidence=evidence)
    assert card["status"] == "EXPLORATORY_ONLY"
    assert card["alpha"] == "NO_DEMONSTRATED_ALPHA"
    assert card["statistical_qualification"] == "INSUFFICIENT_EVIDENCE"
    assert card["gates"]["excess_50bp"]["passed"] and "sample" in card["reasons"]
    assert not card["live_trading_authorized"]
    bad = assess(result, "core_quality", stress={**stress, "phases": [0.10, 0.10, 0.10]})
    assert bad["status"] == "BELOW_TARGET" and "phases" in bad["reasons"]
    assert bad["benchmark_status"] == "PROXY_ONLY"
    with pytest.raises(ValueError, match="benchmark"):
        assess(result, "SPY")


def test_holdout_calendar_amendment_blocks_old_calendar_and_early_review(monkeypatch):
    # Calendar-only software fixture. No future returns or actual approval records.
    assert SPEC["lock"]["through"] == HOLDOUT["superseded_through"] == "2031-12-31"
    assert HOLDOUT["parent_sha256_lf"] == PROTOCOL_ID
    assert HOLDOUT["candidate"] == SPEC["primary"] == "core_quality"
    assert HOLDOUT["through"] == "2032-12-31"
    assert HOLDOUT["min_years"] == 5 and HOLDOUT["min_windows"] == 20
    assert HOLDOUT["early_looks_allowed"] == 0 and HOLDOUT["maximum_unlocks"] == 1
    calendar = xcals.get_calendar("XNYS", start=HOLDOUT["from"], end=HOLDOUT["through"]).sessions
    fixture = pd.DataFrame({"core_quality": 0.0, "SPTR": 0.0, "SPY": 0.0}, index=calendar)
    old = analyze(fixture.loc[:"2031-12-31"], benchmark="SPTR", family_size=42, detail=False)
    full = analyze(fixture, benchmark="SPTR", family_size=42, detail=False)
    first_review = datetime.fromisoformat(HOLDOUT["earliest_review_utc"])
    assert first_review == datetime(2033, 1, 1, tzinfo=UTC)

    def evaluate(result, instant):
        monkeypatch.setattr(
            statistics,
            "datetime",
            SimpleNamespace(
                now=lambda zone: instant.astimezone(zone), fromisoformat=datetime.fromisoformat
            ),
        )
        card = assess(result, "core_quality", evidence={"sample": "INDEPENDENT_LOCKED"})
        assert card["alpha"] == "NO_DEMONSTRATED_ALPHA"
        assert not card["live_trading_authorized"]
        return card["gates"]

    gates = evaluate(old, first_review)
    assert gates["complete_years"]["passed"]
    assert not gates["windows"]["passed"] and not gates["sample"]["passed"]
    assert gates["windows"]["value"] < 20
    assert "AM-20261227-A1-F1" in gates["sample"]["requirement"]
    assert not evaluate(full, first_review - timedelta(microseconds=1))["sample"]["passed"]
    gates = evaluate(full, first_review)
    assert gates["sample"]["passed"] and gates["windows"]["passed"]
    assert gates["complete_years"]["value"] == 6
    for key, value in {
        "start": "2027-01-01",
        "end": "2031-12-31",
        "calendar_aligned": False,
        "sessions": len(calendar) - 1,
        "tail_sessions": 0,
        "window_sessions": 60,
    }.items():
        altered = {**full, "settings": {**full["settings"], key: value}}
        assert not evaluate(altered, first_review)["sample"]["passed"]
    assert not assess(full, "core_quality")["gates"]["sample"]["passed"]


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf, -1.0, -1.5])
def test_invalid_returns_do_not_get_imputed(value):
    frame = _frame()
    frame.iloc[0, 1] = value
    with pytest.raises(ValueError, match="finite paired"):
        analyze(frame)


def test_invalid_pairing_and_budget_rejected():
    df = _frame()
    for bad in (df.iloc[::-1], pd.concat([df, df]), df.reset_index(drop=True), df[["SPY", "SPY"]]):
        with pytest.raises(ValueError):
            analyze(pd.DataFrame(bad))
    with pytest.raises(ValueError, match="family"):
        analyze(df, family_size=0)
    with pytest.raises(ValueError, match="10000"):
        analyze(df, draws=9999)


def test_engineering_requires_individual_evidence_and_forward_times_are_ordered():
    assert engineering_status({})["status"] == "PARTIAL"
    data = {k: {"status": "PASS", "evidence": "QA/" + k} for k in engineering_status({})["checks"]}
    assert engineering_status(data)["status"] == "PASS"
    data["codex"] = {"status": "PASS"}
    assert engineering_status(data)["pending"] == ["codex"]
    data["network"] = {"status": "FAIL", "evidence": "failure.log"}
    assert engineering_status(data)["status"] == "FAIL"
    start = datetime(2027, 1, 2, tzinfo=UTC)
    due = start + timedelta(days=100)
    assert forward_status() == "NOT_STARTED"
    assert forward_status(start, due, as_of=start) == "WAITING_FOR_MATURITY"
    assert forward_status(start, due, as_of=due) == "MATURED_UNVERIFIED"
    assert forward_status(start, due, due, as_of=due) == "VERIFIED"
    with pytest.raises(ValueError, match="timezone"):
        forward_status(start.replace(tzinfo=None), due, as_of=due)
    with pytest.raises(ValueError, match="precede"):
        forward_status(start, due, start, as_of=due)
