"""Checks for source-preserving interventions and chronological model availability."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from alphamosaic.enhanced.archive import Panel
from alphamosaic.enhanced.signals import train
from scripts.verify_prefix import intervention


def _sample() -> Panel:
    days = pd.bdate_range("2018-02-01", periods=10)
    early = date(2018, 2, 2)
    late = date(2018, 2, 12)
    return Panel(
        days=days,
        symbols=["AAA", "BBB"],
        prices=np.full((10, 2), 100.0),
        member=np.ones((10, 2), bool),
        tradable=np.ones((10, 2), bool),
        filings={
            1: [
                {"filed": early, "income": 4, "prior_income": 3, "assets": 30},
                {"filed": late, "income": 8, "prior_income": 4, "assets": 44},
            ]
        },
        links={early: {"AAA": 1}, late: {"AAA": 1, "BBB": 2}},
        industry={early: {"AAA": "prior"}, late: {"AAA": "next"}},
        spy=np.full(10, 240.0),
        digest="test",
    )


def test_interventions_are_causal_and_leave_original_intact():
    panel = _sample()
    short = intervention(panel, 4, "delete")
    altered = intervention(panel, 4, "perturb")
    assert len(short.days) == 5 and len(altered.days) == 10
    assert len(short.filings[1]) == len(short.links) == len(short.industry) == 1
    assert altered.filings[1][1]["income"] == -8
    assert altered.filings[1][0] == panel.filings[1][0]
    assert panel.filings[1][1]["income"] == 8
    assert panel.member.all() and panel.tradable.all()
    assert np.all(panel.prices == 100) and np.all(panel.spy == 240)
    assert np.array_equal(altered.prices[:5], panel.prices[:5])
    assert np.array_equal(short.prices, altered.prices[:5])
    assert not np.array_equal(altered.prices[5:], panel.prices[5:])
    assert not np.shares_memory(short.prices, panel.prices)
    assert len({panel.digest, short.digest, altered.digest}) == 3
    assert train(short, {}, []) == ({}, [])
    with pytest.raises(ValueError, match="cutoff"):
        intervention(panel, 9, "delete")
