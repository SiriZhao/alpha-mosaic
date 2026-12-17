"""Isolated test doubles for the forward contract and the return-panel audit."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from test_backtesting import dataset
from test_stock_selection import UTC_DAY, filing

from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.backtesting.selection import retained, select
from alphamosaic.core.contracts import DataBatch, DataQuality, Status
from alphamosaic.portfolio.selection_forward import check_basket, freeze_basket
from scripts.selection_data import Panel, dow_members, filing_rows, read_links
from scripts.selection_sim import Decision, decision, replay, trade
from scripts.selection_study import family_pvalues


def test_earnings_core_uses_positive_floor_and_one_share_class():
    closes = {s: [100.0] * 126 for s in ("AAA", "BBB", "CCC", "DDD")}
    rows = [
        filing(),
        filing("BBB", income=50.0, prior_income=1.0),
        filing("CCC", cik=1),
        filing("DDD", cik=4, prior_income=-5.0),
    ]
    view = select(closes, rows, UTC_DAY, ReplayConfig(), "earnings_core")
    assert view.target.weights == {"AAA": 1}
    assert view.ranked[0]["lower_annual_income_usd"] == 7
    assert view.excluded == {"CCC": "DUPLICATE_ISSUER", "DDD": "NEED_TWO_PROFITABLE_YEARS"}
    assert view.ranked[0]["score"] == pytest.approx(0.125)


def _sample():
    # Synthetic contract exercise in memory. No mock record is persisted or used as performance evidence.
    data = dataset(210)

    def batches(n):
        out = {}
        for symbol in ["AAA", "BBB", "SPY"]:
            src = "BBB" if symbol == "SPY" else symbol
            who = data.identities[src].model_copy(
                update={"symbol": symbol, "security_type": "ETF" if symbol == "SPY" else "STOCK"}
            )
            rows = [
                r.model_copy(
                    update={
                        "symbol": symbol,
                        "data_quality": DataQuality.HISTORICAL,
                        "pit_status": "RECONSTRUCTED",
                    }
                )
                for r in data.bars[src][:n]
            ]
            out[symbol] = DataBatch(identity=who, bars=rows, status=Status.OK, evidence=[])
        return out

    orig = batches(102)
    later = batches(165)
    cutoff = orig["AAA"].bars[-1].observed_at + timedelta(minutes=2)
    issued = cutoff + timedelta(minutes=1)
    universe = ["AAA", "BBB"]
    allocation = {"AAA": 1.0}
    plan = freeze_basket(allocation, universe, orig, cutoff, issued, 10, 5)
    anchor = {
        "run_id": "a" * 32,
        "universe": universe,
        "acceptance": "REAL_DATA",
        "cutoff": cutoff.isoformat(),
        "selection": {"weights": allocation},
        "selection_forward": plan,
        "freeze_requested": True,
        "parameters": {"fee_bps": 10, "slippage_bps": 5},
    }
    follow = {
        "run_id": "b" * 32,
        "acceptance": "REAL_DATA",
        "universe": universe,
        "cutoff": later["AAA"].bars[-1].observed_at.isoformat(),
    }
    return anchor, orig, follow, later


def test_exact_first_open_63rd_close_and_null_pending():
    a, b, c, d = _sample()
    pending = check_basket(a, b, None, None)
    assert pending["status"] == "PENDING_HORIZON" and pending["return"] is None
    early = {
        **c,
        "cutoff": (datetime.fromisoformat(c["cutoff"]) - timedelta(microseconds=1)).isoformat(),
    }
    assert check_basket(a, b, early, d)["return"] is None
    out = check_basket(a, b, c, d)
    assert not out["qualified"] and not out["broker_enabled"]
    assert out["status"] == "OBSERVED_DIAGNOSTIC"
    assert out["entry_session"] == str(d["AAA"].bars[102].session)
    assert out["end_session"] == str(d["AAA"].bars[164].session)
    assert out["return"] == pytest.approx(1.002**62 * (1 - 0.0015) / (1 + 0.0015) - 1)
    assert out["spy_return"] == pytest.approx(0.999**62 - 1)
    assert out["equal_return"] == pytest.approx((1.002**62 + 0.999**62) / 2 * 0.9985 / 1.0015 - 1)
    assert a["selection_forward"]["return"] is None


@pytest.mark.parametrize(
    "change",
    [
        "revision",
        "basis",
        "earlier",
        "other",
        "fixture",
        "zero",
        "truncated",
        "future",
        "inference",
        "wrong_symbol",
    ],
)
def test_block_bad_later_study(change):
    anchor, original, later, updated = _sample()
    bars = updated["AAA"].bars
    if change == "revision":
        anchor["selection_forward"]["fee_bps"] = 0
    elif change == "basis":
        updated["AAA"] = updated["AAA"].model_copy(
            update={"bars": [b.model_copy(update={"adjustment_policy": "SPLIT"}) for b in bars]}
        )
    elif change == "earlier":
        later["cutoff"] = anchor["cutoff"]
    elif change == "other":
        later["universe"] = ["AAA", "ZZZ"]
    elif change == "fixture":
        later["acceptance"] = "FIXTURE"
    elif change == "zero":
        bars[102] = bars[102].model_copy(update={"volume": 0.0})
    elif change == "truncated":
        del bars[:103]
    elif change == "future":
        bars[130] = bars[130].model_copy(update={"known_at": datetime(2030, 1, 1, tzinfo=UTC)})
    elif change == "inference":
        bars[110] = bars[110].model_copy(update={"data_quality": DataQuality.MODEL_INFERENCE})
    else:
        bars[110] = bars[110].model_copy(update={"symbol": "ZZZ"})
    with pytest.raises(ValueError):
        check_basket(anchor, original, later, updated)


def test_empty_issuer_update_does_not_refresh_or_look_forward(tmp_path, caplog):
    days = pd.DatetimeIndex(["2021-09-27", "2021-10-05", "2021-10-07", "2021-11-12"])
    source = tmp_path / "wikicik"
    source.mkdir()
    pd.DataFrame(
        {
            "date": [datetime.fromisoformat(str(days[i])).date() for i in (0, 1, 3)],
            "Symbol": ["ABC"] * 3,
            "CIK": ["123", None, "999"],
        }
    ).to_parquet(source / "day.parquet")
    links = read_links(tmp_path, ["wikicik/day.parquet"])
    assert "2021-10-05" in caplog.text and len(links) == 2
    mask = np.ones((4, 1), dtype=bool)
    p = Panel(days, ["ABC"], mask.astype(float), mask, mask, {}, links, np.ones(4))
    assert p.identities(2, "sp500") == {"ABC": 123}
    for i in (0, 3):
        with pytest.raises(ValueError, match="stale"):
            p.identities(i, "sp500")


def test_membership_rename_acquisition_and_interval_bounds():
    assert "T" in dow_members("2015-03-18") and "T" not in dow_members("2015-03-19")
    assert dow_members("2017-08-31")["DD-201708"] == 30554
    assert dow_members("2017-09-01")["DD"] == 1666700
    assert dow_members("2019-03-19")["DIS"] != dow_members("2019-03-20")["DIS"]
    assert "NVDA" not in dow_members("2024-11-07") and "NVDA" in dow_members("2024-11-08")
    assert all(len(dow_members(str(y) + "-10-01")) == 30 for y in range(2014, 2026))


def test_archive_join_asset_duration_and_units():
    accession = "0000000001-22-000001"
    sub = pd.DataFrame(
        [
            dict(
                cik="1",
                adsh=accession,
                form="10-K",
                fp="FY",
                accepted="2022-06-01 16:30:00",
                filed="20220601",
                period="20211231",
            )
        ]
    )
    common = dict(adsh=accession, version="us-gaap/2022", segments="", coreg="", uom="USD")
    nums = pd.DataFrame(
        [
            {**common, "ddate": "20211231", "qtrs": "0", "tag": "Assets", "value": "100.0"},
            {**common, "ddate": "20211231", "qtrs": "4", "tag": "NetIncomeLoss", "value": "10.0"},
            {**common, "ddate": "20201231", "qtrs": "4", "tag": "NetIncomeLoss", "value": "7.0"},
            {**common, "ddate": "20201231", "qtrs": "1", "tag": "NetIncomeLoss", "value": "40.0"},
        ]
    )
    assert filing_rows(sub, nums, {1}, UTC_DAY)[1][0]["prior_income"] == 7
    for key, value in {
        "adsh": "xxx",
        "uom": "EUR",
        "coreg": "subsidiary",
        "version": "custom",
        "ddate": "20191231",
        "value": "NaN",
        "segments": "product",
    }.items():
        altered = nums.copy()
        altered.loc[2, key] = value
        assert not filing_rows(sub, altered, {1}, UTC_DAY)
    conflict = pd.concat([nums, nums.iloc[[2]].assign(value="12.0")])
    assert not filing_rows(sub, conflict, {1}, UTC_DAY)


def test_locked_positions_and_cost_ledger():
    current = np.array([0.7, 0.2, 0])
    target = np.array([0.0, 0.0, 1.0])
    w, net, turnover = trade(current, target, np.array([True, False, False]), 0.01)
    assert w.sum() == pytest.approx(1)
    assert w[0] * net == pytest.approx(0.7)
    assert turnover == pytest.approx(0.2 + net - 0.7)
    assert net == pytest.approx(1 - 0.01 * turnover)
    with pytest.raises(ValueError):
        trade(current, target * 2, np.array([False] * 3), 0.01)


def test_replay_next_close_cash_and_unpriced_exits():
    days = pd.bdate_range("2022-01-03", periods=6)
    prices = np.array([[1.0, 1.0], [2.0, 1.0], [2.0, 1.0], [3.0, 1.0], [4.0, 1.0], [4.0, 1.0]])
    active = np.ones_like(prices, dtype=bool)
    p = Panel(days, ["A", "B"], prices, active.copy(), active, {}, {}, np.ones(len(days)))
    choices = [Decision(0, {"test": np.array([0.5, 0.5])}, {}, [])]
    net, audit = replay(p, active, choices, 2, 6, "test", 15)
    assert np.prod(1 + net) == pytest.approx(1.5 / (1 + 0.0015))
    assert not audit["unpriced_exits"]
    assert audit["contributions"][0] == pytest.approx(0.5 / (1 + 0.0015))
    assert net[0] == pytest.approx(1 / (1 + 0.0015) - 1)
    prices[3:, 0] = np.nan
    p.tradable[3:, 0] = False
    net, audit = replay(p, active, choices, 2, 6, "test", 0)
    assert len(audit["unpriced_exits"]) == 1 and np.prod(1 + net) == pytest.approx(1)
    net, _ = replay(p, active, choices, 2, 6, "test", 0, exit_loss=True)
    assert np.prod(1 + net) == pytest.approx(0.5)
    p.tradable[1, 0] = False
    net, audit = replay(p, active, choices, 2, 6, "test", 0)
    assert audit["missed_entries"] == 1 and not audit["unpriced_exits"]


def test_symbol_entry_and_future_changes_cannot_reach_decision():
    import exchange_calendars as xcals

    days = (
        xcals.get_calendar("XNYS").sessions_in_range("2022-01-03", "2022-11-01").tz_localize(None)
    )
    prices = np.ones((len(days), 3))
    mask = np.ones_like(prices, dtype=bool)
    docs = {
        n: [
            filing(cik=n, accession=f"{n:010d}-22-000001", income=float(n + 10)).model_dump(
                exclude={"symbol"}
            )
        ]
        for n in (1, 2, 3)
    }
    names = ["AAA", "BBB", "CCC"]
    p = Panel(
        days,
        names,
        prices,
        mask.copy(),
        mask,
        docs,
        {datetime.fromisoformat(str(days[130])).date(): dict(zip(names, (1, 2, 3), strict=True))},
        np.ones(len(days)),
    )
    mask[100, 2] = False
    original = decision(p, mask, 150, "sp500")
    assert original.counts["prices"] == 2 and original.selected == ["BBB"]
    prices[151:, :] = 100
    p.links[p.date_at(151)] = {"AAA": 2}
    assert decision(p, mask, 150, "sp500").selected == original.selected


def test_buffer_can_only_retain_eligible_names_within_the_fixed_band():
    ranking = list("ABCDE")
    assert retained(ranking, set(), 2) == ["A", "B"]
    assert retained(ranking, {"C", "E", "X"}, 2) == ["C", "A"]
    assert retained(ranking, {"B", "C", "D"}, 2) == ["B", "C"]
    assert not retained(ranking, {"A"}, 0)
    with pytest.raises(ValueError):
        retained(["A", "A"], set(), 1)


def test_multiplicity_and_null_evidence():
    values = np.array([[0.1] * 24, [-0.1] * 24, [0.0] * 24])
    p = family_pvalues(values)
    assert 0 < p[0] < 0.01 and p[1:] == [1.0, 1.0]
    with pytest.raises(ValueError):
        family_pvalues(np.full((1, 5), np.nan))
