"""Small cash-and-share counterexamples independent of the research simulator."""

from __future__ import annotations

import csv
import gzip
import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from test_independent_dividend_payment import FixedTargets, fixture_data, payment_config

from alphamosaic.backtesting.replay import PaperReplayEngine
from alphamosaic.enhanced.reference import regression
from alphamosaic.enhanced.statistics import analyze
from alphamosaic.enhanced.verification import (
    RawDay,
    ReferenceMarks,
    raw_oracle,
    verify_directory,
)
from scripts.verify_enhanced import _core_targets, audit_inference


def _journal(folder: Path, *, altered: str = "") -> None:
    # Buy two units at 100, narrowly funded. On the last day an unpriced exit
    # writes off the remaining two units. No interest or dividend cash.
    dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
    holdings = [[dates[0], "AAA", 2, 100], [dates[1], "AAA", 2, 120]]
    trades = [
        [dates[0], "2023-12-29", "AAA", 2, 100, 0.2, 0.1, "REBALANCE"],
        [dates[2], dates[2], "AAA", -2, 0, 0, 0, "UNPRICED_ZERO"],
    ]
    if altered == "timing":
        trades[0][1] = dates[0]
    if altered == "fee":
        trades[0][5] = 0
    if altered == "shares":
        holdings[1][2] = 3
    if altered == "duplicate":
        holdings.append(holdings[-1])
    if altered == "zero":
        trades[1][-1] = "REMOVAL"
    if altered == "missing":
        holdings.pop()
    if altered == "extra":
        trades.append(["2024-01-05", dates[-1], "AAA", 1, 1, 0, 0, "REBALANCE"])
    for name, headers, rows in (
        ("positions", "date symbol quantity price", holdings),
        ("trades", "date signal_date symbol quantity price commission slippage reason", trades),
        ("pnl", "symbol net_dollars", [["AAA", -200.4 if altered == "net" else -200.3]]),
    ):
        with gzip.open(folder / f"{name}.csv.gz", "wt", encoding="utf8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(headers.split())
            writer.writerows(rows)
    with (folder / "daily.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            "date nav cash return spy_return sptr_return turnover commission slippage".split()
        )
        writer.writerow([dates[0], 999.7, 799.7, -0.0003, 0, 0, 0.2, 0.2, 0.1])
        writer.writerow([dates[1], 1039.7, 799.7, 1039.7 / 999.7 - 1, 0.01, 0.02, 0, 0, 0])
        writer.writerow(
            [
                dates[2],
                799.7,
                799.7 if altered != "cash" else 800,
                799.7 / 1039.7 - 1,
                -0.01,
                -0.02,
                0,
                0,
                0,
            ]
        )


def test_journal_calendar_costs_and_euler_contributions(tmp_path: Path):
    _journal(tmp_path)
    result = verify_directory(tmp_path, initial_cash=1000)
    assert result["ending_nav"] == pytest.approx(799.7)
    assert result["net_pnl_usd"] == pytest.approx({"AAA": -200.3})
    assert result["turnover"] == pytest.approx(0.2)
    assert result["max_drawdown"] == pytest.approx(799.7 / 1039.7 - 1)
    assert result["unpriced_exits"] == [
        {"date": "2024-01-04", "symbol": "AAA", "assumption": "UNPRICED_ZERO"}
    ]
    formal = result["attribution"]["SPTR"]
    assert formal["active_dollars"] == pytest.approx(799.7 - 1000 * 1.02 * 0.98)
    assert formal["tracking_error"] == pytest.approx(
        np.std([1039.7 / 1000 - 1 - 0.02, 799.7 / 1039.7 - 1 + 0.02], ddof=1) * np.sqrt(252)
    )
    totals = {p["symbol"]: p["active_dollars"] for p in formal["components"]}
    assert totals["$commission"] == pytest.approx(-0.2 * 0.98)
    assert totals["AAA"] == pytest.approx((40 - 200 * 0.02) * 0.98 - 240 + 240 * 0.02)
    assert sum(totals.values()) == pytest.approx(formal["active_dollars"])
    assert abs(formal["tracking_error_residual"]) < 1e-12
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    "altered", ["timing", "fee", "shares", "duplicate", "zero", "missing", "extra", "net", "cash"]
)
def test_journal_corruption_is_not_absorbed(tmp_path: Path, altered: str):
    _journal(tmp_path, altered=altered)
    with pytest.raises(ValueError):
        verify_directory(tmp_path, initial_cash=1000)


def test_external_mark_or_liquidity_conflict_blocks_acceptance(tmp_path: Path):
    _journal(tmp_path)
    days = ("2024-01-02", "2024-01-03", "2024-01-04")
    quotes = {
        "AAA": np.array([100.0, 120.0, np.nan]),
        "SPY": np.array([1, 1.01, 0.9999]),
        "SPTR": np.array([1, 1.02, 0.9996]),
    }
    allowed = {"AAA": np.array([True, True, False])}
    marks = ReferenceMarks(
        days, quotes, allowed, (frozenset({"AAA"}), frozenset({"AAA"}), frozenset())
    )
    assert (
        verify_directory(tmp_path, initial_cash=1000, reference=marks)["marks"]
        == "INDEPENDENT_ARCHIVE"
    )
    quotes["AAA"][1] = 118
    with pytest.raises(ValueError, match="external close"):
        verify_directory(tmp_path, initial_cash=1000, reference=marks)
    allowed["AAA"][0] = False
    with pytest.raises(ValueError, match="blocked date"):
        verify_directory(tmp_path, initial_cash=1000, reference=marks)


def test_raw_gap_halt_dividend_split_and_exit_hand_calculation():
    result = raw_oracle(
        [
            RawDay(date(2024, 1, 2), D(120), D(121), prior_order=10),
            RawDay(date(2024, 1, 3), None, D(121), prior_order=-8),
            RawDay(date(2024, 1, 4), D(120), D(120), dividend=D(1), pay_date=date(2024, 1, 5)),
            RawDay(date(2024, 1, 5), D(60), D(60), split=2),
            RawDay(date(2024, 1, 8), D(60), D(60), prior_order=-8, prior_capacity=4),
            RawDay(date(2024, 1, 9), None, D(0), delisting_cash_per_share=D(2)),
        ],
        fee_bp=D(10),
        slippage_bp=D(5),
    )
    assert [r["shares"] for r in result] == [8, 8, 8, 16, 12, 0]
    assert [r["unfilled"] for r in result] == [2, -8, 0, 0, -4, 0]
    assert [r["receivable"] for r in result] == [0, 0, 8, 8, 0, 0]
    assert result[0]["slippage"] == D("0.48")
    assert result[0]["fee"] == D("0.96048")
    assert result[0]["cash"] == D("38.55952")
    assert [r["nav"] for r in result[:4]] == [D("1006.55952")] * 4
    assert result[4]["cash"] == D("286.19964")
    assert result[5]["nav"] == D("310.19964")


def test_decimal_oracle_agrees_with_original_raw_open_engine():
    data = fixture_data(split_ratio=2, through="2024-01-09")
    config = payment_config(rebalance_sessions=21, fee_bps=10, slippage_bps=5)
    engine = PaperReplayEngine().run(
        data,
        FixedTargets({date(2024, 1, 2): {"AAA": 1}}),
        "hand-oracle",
        config,
        schedule_policy="FIRST_ELIGIBLE_OPEN_THEN_INTERVAL",
    )
    expected = raw_oracle(
        [
            RawDay(date(2024, 1, 2), D(100), D(100)),
            RawDay(date(2024, 1, 3), D(100), D(100), prior_order=10),
            RawDay(date(2024, 1, 4), D(99), D(99), dividend=D(1), pay_date=date(2024, 1, 8)),
            RawDay(date(2024, 1, 5), D("49.5"), D("49.5"), split=2),
            RawDay(date(2024, 1, 8), D("49.5"), D("49.5")),
            RawDay(date(2024, 1, 9), D("49.5"), D("49.5")),
        ],
        fee_bp=D(10),
        slippage_bp=D(5),
    )
    for recorded, wanted in zip(engine.equity, expected, strict=True):
        assert str(recorded.session) == wanted["session"]
        assert recorded.nav == pytest.approx(float(wanted["nav"]))
        assert recorded.cash == pytest.approx(float(wanted["cash"]))
        assert recorded.positions.get("AAA", 0) == wanted["shares"]
        assert sum(recorded.receivables.values()) == wanted["receivable"]
    assert len(engine.fills) == 1 and engine.fills[0].quantity == 9
    assert engine.unfilled_orders[0]["quantity"] == 1
    assert engine.fees == pytest.approx(float(expected[1]["fee"]))
    assert engine.slippage_cost == pytest.approx(float(expected[1]["slippage"]))


def test_hac_against_full_bartlett_weight_matrix():
    rng = np.random.default_rng(77)
    factors = pd.DataFrame(
        rng.normal(0, 0.01, (165, 7)),
        columns=pd.Index("market smb hml rmw cma momentum rf".split()),
    )
    daily = np.array(
        factors.market * 1.3 + factors.rf + np.cumsum(rng.normal(0, 0.0002, len(factors)))
    )
    estimate = regression(daily, factors, lags=21)
    ticks = np.arange(len(factors))
    kernel = np.maximum(0, 1 - abs(ticks[:, None] - ticks[None, :]) / 22)
    for key, cols in (("CAPM", 1), ("FF5_MOM", 6)):
        x = np.column_stack([np.ones(len(factors)), factors.iloc[:, :cols].values])
        y = daily - factors["rf"].to_numpy()
        loadings = np.linalg.pinv(x)
        coeffs = loadings @ y
        residuals = y - x @ coeffs
        covariance = loadings @ (np.outer(residuals, residuals) * kernel) @ loadings.T
        rows = list(estimate[key]["coefficients"].values())
        np.testing.assert_allclose([r["estimate"] for r in rows], coeffs, atol=1e-12)
        np.testing.assert_allclose(
            [r["se"] for r in rows], np.sqrt(np.diag(covariance)), atol=1e-12
        )


def test_independent_targets_handle_visibility_and_dual_class():
    dates = tuple(pd.bdate_range("2018-01-02", periods=150).strftime("%Y-%m-%d"))
    prices = {s: np.linspace(90, 103, len(dates)) for s in ("AAA", "AAB", "BBB")}
    trade = {s: np.ones(len(dates), bool) for s in prices}
    feed = ReferenceMarks(dates, prices, trade, tuple(frozenset(prices) for _ in dates))
    facts = {
        "links": {dates[-3]: {"AAA": 1, "AAB": 1, "BBB": 2}},
        "filings": {
            "1": [
                {
                    "filed": dates[0],
                    "period": "2017-12-31",
                    "accepted_at": dates[0] + "T20:00:00+00:00",
                    "income": 250,
                    "prior_income": 210,
                    "assets": 900,
                }
            ],
            "2": [
                {
                    "filed": dates[-1],
                    "period": "2018-01-31",
                    "accepted_at": dates[-1] + "T20:00:00+00:00",
                    "income": 800,
                    "prior_income": 300,
                    "assets": 900,
                }
            ],
        },
    }
    amount = {s: np.ones(len(dates)) for s in prices}
    amount["AAB"] *= 3
    got, count = _core_targets(feed, amount, facts, len(dates) - 1, set())
    assert got == {"SPY": 0.6, "AAB": 0.4 / 30} and count == 1
    amount["AAB"][:] = np.nan
    got, count = _core_targets(feed, amount, facts, len(dates) - 1, set())
    assert got == {"SPY": 0.6, "AAA": 0.4 / 30} and count == 1


def test_independent_inference_from_nav_rejects_relabelled_results(tmp_path: Path):
    rng = np.random.default_rng(345)
    dates = pd.bdate_range("2015-01-02", periods=1301)
    frame = pd.DataFrame(
        rng.normal(0, 0.01, (1301, 3)),
        index=dates,
        columns=pd.Index(["SPTR", "SPY", "core_quality"]),
    )
    frame.to_csv(tmp_path / "returns.csv.gz", index_label="date")
    book = tmp_path / "core_quality"
    book.mkdir()
    nav = 100000 * (1 + frame["core_quality"]).cumprod()
    raw = pd.DataFrame({"nav": nav, "sptr_return": frame["SPTR"], "spy_return": frame["SPY"]})
    raw.loc[pd.Timestamp("2014-12-31")] = [100000.0, 0.0, 0.0]
    raw.sort_index().to_csv(book / "daily.csv", index_label="date")
    stats = analyze(frame, benchmark="SPTR", family_size=42, detail=True)
    for section in ("annual", "windows", "rolling"):
        pd.DataFrame(stats[section]).to_csv(tmp_path / (section + ".csv"), index=False)
    output = tmp_path / "inference.json"
    output.write_text(json.dumps(stats), encoding="utf8")
    check = audit_inference(tmp_path)
    assert check["check"] == "PASS" and check["windows"] == 20
    assert check["blocks"]["4"]["max_absolute_error"] < 1e-10
    assert check["path_diagnostics"]["csv_rows"]["rolling"] == 3 * (1301 - 251)
    assert check["path_diagnostics"]["metric_comparisons"] > 75
    original = stats["metrics"]["core_quality"]["beta"]
    stats["metrics"]["core_quality"]["beta"] = 3.0
    output.write_text(json.dumps(stats), encoding="utf8")
    with pytest.raises(ValueError, match="beta"):
        audit_inference(tmp_path)
    stats["metrics"]["core_quality"]["beta"] = original
    output.write_text(json.dumps(stats), encoding="utf8")
    altered = pd.DataFrame(stats["windows"])
    altered.loc[0, "start"] = "2014-12-31"
    altered.to_csv(tmp_path / "windows.csv", index=False)
    with pytest.raises(ValueError, match="misaligned windows calendar"):
        audit_inference(tmp_path)
    pd.DataFrame(stats["windows"]).to_csv(tmp_path / "windows.csv", index=False)
    stats["metrics"]["core_quality"]["bootstrap"]["4"]["p_adjusted"] = -1
    output.write_text(json.dumps(stats), encoding="utf8")
    with pytest.raises(AssertionError):
        audit_inference(tmp_path)
