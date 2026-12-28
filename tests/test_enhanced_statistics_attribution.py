"""Independent contribution identities and dated attribution metadata."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from scripts.attribution_archive import (
    CASH,
    ETF,
    UNMAPPED,
    Histories,
    _add_source,
    _sha,
    aggregate,
    contributions,
    issuer_checks,
    market_states,
    qr_bartlett,
    signal_exposure,
    source_windows,
    stress,
)


def _data() -> dict:
    return {
        "links": {"2019-03-02": {"A": 1, "B": 1, "DIS": 1001039}, "2019-04-01": {"A": 2}},
        "sectors": {
            "2019-03-02": {"A": "Healthcare", "B": "Health"},
            "2019-04-01": {"A": "Energy"},
        },
        "filings": {
            "1": [
                {
                    "period": "2018-12-31",
                    "filed": "2019-03-05",
                    "accepted_at": "2019-03-05 23:40:00+00:00",
                    "assets": 12e9,
                }
            ]
        },
    }


def test_dated_mapping_and_financial_visibility():
    maps = Histories(_data())
    assert maps.labels("2019-03-02", "A") == (UNMAPPED,) * 4
    assert maps.labels("2019-03-05", "A") == ("1", "Healthcare", "Health Care", UNMAPPED)
    assert maps.labels("2019-03-06", "B") == ("1", "Health", "Health Care", "10_TO_100B")
    assert maps.labels("2019-04-01", "A")[0] == "1"
    assert maps.labels("2019-04-02", "A") == ("2", "Energy", "Energy", UNMAPPED)
    assert maps.labels("2019-05-20", "A") == (UNMAPPED,) * 4
    assert maps.labels("2019-03-19", "DIS")[0] == "1001039"
    assert maps.labels("2019-03-20", "DIS")[0] == UNMAPPED
    assert maps.labels("2019-03-06", "SPY") == (ETF,) * 4
    assert maps.labels("2019-03-06", "$cash_drag") == (CASH,) * 4
    data = _data()
    data["filings"]["1"].append(data["filings"]["1"][0].copy())
    assert Histories(data).labels("2019-03-06", "A")[-1] == UNMAPPED


def test_issuer_groups_only_known_mappings_and_excludes_spy():
    holdings = pd.DataFrame(
        {
            "date": ["2019-03-06"] * 4,
            "symbol": ["A", "B", "SPY", "C"],
            "weight": [0.03, 0.04, 0.6, 0.1],
        }
    )
    info, grouped = issuer_checks(holdings, "date", Histories(_data()))
    assert grouped.symbols.tolist() == ["A|B"]
    assert info["peak_known_weight"] == pytest.approx(0.07)
    assert info["unknown_weight_mean"] == pytest.approx(0.1)
    assert info["unknown_rows"] == info["known_multiple_class_dates"] == 1
    assert info["known_over_five_percent_dates"] == 1


def test_linked_and_accounting_pnl_differ_but_reconcile():
    # Start with $1,000. Buy one at $600, $2 costs, $398 cash. Value
    # rises to $660, then we sell at $650 for $3 costs. Final $1,045.
    days = ["2019-03-06", "2019-03-07", "2019-03-08"]
    nav = pd.DataFrame({"date": days, "nav": [998, 1058, 1045], "sptr_return": [0, 0.1, -0.05]})
    positions = pd.DataFrame(
        {
            "date": days[:2],
            "symbol": ["A"] * 2,
            "quantity": [1.0, 1.0],
            "price": [600.0, 660.0],
        }
    )
    trades = pd.DataFrame(
        {
            "date": days[::2],
            "symbol": ["A"] * 2,
            "quantity": [1.0, -1.0],
            "price": [600.0, 650.0],
            "commission": [1, 2],
            "slippage": [1, 1],
            "reason": ["REBALANCE", "REBALANCE"],
        }
    )
    rows, path = contributions(nav, positions, trades, 1000)
    summary = aggregate(rows, "sleeve", 2).set_index("sleeve")
    assert summary.loc["STOCKS", "net_usd"] == pytest.approx(45)
    assert summary.loc["STOCKS", "linked_gross_usd"] == pytest.approx(23)
    assert summary.loc["STOCKS", "linked_cost_usd"] == pytest.approx(-4.9)
    assert summary.loc[CASH, "linked_net_usd"] == pytest.approx(-18.1)
    assert summary.linked_net_usd.sum() == pytest.approx(0, abs=1e-10)
    te = np.std([0.058 - 0.1, 1045 / 1058 - 1 + 0.05], ddof=1) * np.sqrt(252)
    assert summary.te_net.sum() == pytest.approx(te)
    states = market_states(rows, path)
    assert states.groupby("partition").days.sum().eq(2).all()
    assert states.loc[states.partition != "year", "excess"].isna().all()
    assert states.SPY_CORE_weight.eq(0).all()
    source = pd.DataFrame({"A": ["X", "Y", "Y"]}, index=pd.Index(days))
    annotated = _add_source(rows, source, trades)
    assert annotated.loc[annotated.symbol == "A", "source_status"].tolist() == ["SWITCH", "SAME"]
    trades.loc[1, "reason"] = "UNPRICED_LAST"
    annotated = _add_source(rows, source, trades)
    assert "UNPRICED_EXIT" in annotated.source_status.tolist()
    with pytest.raises(AssertionError):
        contributions(nav.assign(nav=[998, 1059, 1045]), positions, trades, 1000)


def test_source_flags_only_use_lookback_and_hash_rejection(tmp_path):
    keys = pd.bdate_range("2018-01-01", periods=127).strftime("%Y-%m-%d")
    source = pd.DataFrame({"A": ["X"] * 126 + ["Y"], "B": ["X"] * 125 + [None, None]}, index=keys)
    targets = pd.DataFrame(
        {"signal_date": [keys[-2], keys[-1], keys[-1]], "symbol": ["A", "A", "B"]}
    )
    assert source_windows(targets, source).source_window.tolist() == [
        "SINGLE",
        "MIXED",
        "INCOMPLETE",
    ]
    path = tmp_path / "sample.csv"
    path.write_text("a", encoding="utf8")
    checksum = _sha(path)
    path.write_text("b", encoding="utf8")
    with pytest.raises(ValueError, match="checksum mismatch"):
        _sha(path, checksum)


def test_signal_exposure_dates_are_lagged_for_existing_holdings():
    rows = pd.DataFrame(
        {
            "date": ["2020-01-03", "2020-01-06", "2020-01-06"],
            "prior": ["2020-01-02", "2020-01-03", "2020-01-03"],
            "symbol": ["A", "A", "B"],
            "weight": [0.01, 0.02, 0.0],
            "sleeve": ["STOCKS"] * 3,
        }
    )
    signals = pd.DataFrame(
        {
            "date": ["2020-01-02", "2020-01-03", "2020-01-06"],
            "symbol": ["A", "A", "B"],
            "source_window": ["SINGLE", "MIXED", "SINGLE"],
        }
    )
    assert signal_exposure(rows, signals).planned_source.tolist() == ["SINGLE", "MIXED", "SINGLE"]


def test_stress_requires_consistent_exclusions_and_daily_path():
    ledgers = pd.DataFrame(
        {"symbol": ["A", "B", "C"], "sleeve": ["STOCKS"] * 3, "net_usd": [100.0, 70.0, 50.0]}
    )
    path = pd.DataFrame(
        {
            "date": ["2020-01-02", "2020-01-03"],
            "benchmark": [0.0, 0.0],
            "strategy": [0.0, 0.0],
        }
    )
    keys = {
        "base": [],
        "drop_1": ["A"],
        "drop_2": ["B"],
        "drop_3": ["C"],
        "drop_three": ["A", "B", "C"],
        "cost_30_drop_1": ["A"],
    }
    cases: dict[str, dict[str, Any]] = {
        name: dict(
            exclude=names,
            cagr=0.0,
            excess_cagr=0.0,
            max_drawdown=0.0,
            ending_nav=1000.0,
            forced_exits=0,
            unpriced_exits=0,
            phase=0,
            bp=15,
            top={"A": 100.0, "B": 70.0, "C": 50.0},
        )
        for name, names in keys.items()
    }
    daily = pd.DataFrame({k: [0.0, 0.0] for k in cases}, index=pd.to_datetime(path.date))
    assert len(stress(daily, cases, ledgers, path, 1000)) == 6
    cases["drop_1"]["exclude"] = ["B"]
    with pytest.raises(ValueError, match="different exclusions"):
        stress(daily, cases, ledgers, path, 1000)
    cases["drop_1"]["exclude"] = ["A"]
    daily.loc[daily.index[0], "drop_1"] = 0.001
    with pytest.raises(AssertionError):
        stress(daily, cases, ledgers, path, 1000)


def test_bartlett_zero_padded_endpoints_match_direct_lag_formula():
    x = np.ones((5, 1))
    y = np.array([1.0, 4.0, 0.0, 2.0, 3.0])
    estimate, error = qr_bartlett(x, y, 2)
    residual = y - 2.0
    meat = (
        sum(residual**2)
        + (4 / 3) * (residual[:-1] @ residual[1:])
        + (2 / 3) * (residual[:-2] @ residual[2:])
    )
    assert estimate[0] == pytest.approx(2.0)
    assert error[0] == pytest.approx(np.sqrt(meat) / 5)
    assert qr_bartlett(x, y, 0)[1][0] == pytest.approx(np.std(y) / np.sqrt(5))
    with pytest.raises(ValueError, match="invalid regression"):
        qr_bartlett(np.ones((5, 2)), y, 2)
