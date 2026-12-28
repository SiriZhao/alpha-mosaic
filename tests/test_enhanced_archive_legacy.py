"""Small accounting and immutable-regression tests; no real-source fixtures."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from alphamosaic.enhanced.archive import Panel
from scripts.legacy_compare import compare
from scripts.legacy_events import RIGHTS, event_review
from scripts.legacy_ledger import INITIAL, linked_attribution
from scripts.selection_sim import Decision


def panel() -> Panel:
    return Panel(
        days=pd.DatetimeIndex(["2017-07-21", "2017-07-24", "2017-07-25", "2017-07-26"]),
        symbols=["RAI-201707"],
        prices=np.array([[100.0], [100.0], [110.0], [99.0]]),
        member=np.array([[True], [True], [True], [False]]),
        tradable=np.ones((4, 1), dtype=bool),
        filings={},
        links={},
        spy=np.array([100.0, 100.0, 105.0, 112.0]),
        close=np.array([[100.0], [100.0], [110.0], [99.0]]),
        source=np.zeros((4, 1), dtype=int),
        metadata={"source_codes": ["tiingo"]},
    )


def test_linked_excess_and_full_revaluation():
    p = panel()
    targets = [Decision(0, {"fixed": np.ones(1)}, {}, ["RAI-201707"])]
    groups = {0: {0: {"sector": "TEST", "assets_bucket": "Q1", "momentum_bucket": "Q3"}}}
    vector = np.array([1.1 / 1.0015 - 1, -0.1])
    summary, frames = linked_attribution(p, targets, 2, 4, "fixed", vector, groups)
    assert summary["terminal"] == pytest.approx(0.99 * INITIAL / 1.0015)
    assert summary["spy_terminal"] == pytest.approx(1.12 * INITIAL)
    assert summary["commission_paid"] == pytest.approx(0.001 * INITIAL / 1.0015)
    assert summary["slippage_paid"] == pytest.approx(0.0005 * INITIAL / 1.0015)
    assert sum(summary["linked_usd"].values()) == pytest.approx(summary["active_usd"])
    assert frames["positions"].shape[0] == 2
    with pytest.raises(AssertionError):
        linked_attribution(p, targets, 2, 4, "fixed", vector + 0.0001, groups)
    p.tradable[1, 0] = False
    with pytest.raises(ValueError, match="unfilled"):
        linked_attribution(p, targets, 2, 4, "fixed", vector, groups)


def test_terms_never_treated_as_receipts_or_quotes():
    p = panel()
    before = p.prices.copy()
    (event,) = event_review(p)
    assert event["cash_usd"] == 29.44 and event["share_ratio"] == 0.526
    assert event["successor"] == "BTI"
    assert event["realized_proceeds"] is None and event["receipt_date"] is None
    np.testing.assert_array_equal(p.prices, before)
    p.metadata["source_codes"] = ["yahoo"]
    assert event_review(p)[0]["cash_leg_to_last_quote"] is None
    assert all(row.source.startswith("https://") for row in RIGHTS.values())


def test_regression_outputs_cannot_hide_missing_or_nonfinite_values(tmp_path: Path):
    source = tmp_path / "expected.csv"
    copy = tmp_path / "new.csv"
    source.write_bytes(b"ticker,cagr\r\nAAA,0.1\r\n")
    copy.write_bytes(b"ticker,cagr\nAAA,0.1\n")
    assert compare(source, copy, 1)["normalized_identical"]
    copy.write_bytes(b"ticker,cagr\nAAA,0.1000000005\n")
    assert compare(source, copy, 1)["within_tolerance"]
    copy.write_bytes(b"ticker,cagr\nAAA,nan\n")
    assert not compare(source, copy, 1)["within_tolerance"]
    copy.write_bytes(b"ticker,cagr\n")
    with pytest.raises(ValueError, match="row count"):
        compare(source, copy, 1)
