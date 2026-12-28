"""Hand-calculated synthetic properties. These tests never claim market evidence."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest
from test_agent_profile import call, connection

from alphamosaic.core.progress import InterruptedStudy, StudyProgress
from alphamosaic.core.service import ApplicationService
from alphamosaic.enhanced import store
from alphamosaic.enhanced.allocation import Allocator, _project, choose, risk_mix
from alphamosaic.enhanced.archive import Panel
from alphamosaic.enhanced.experiment import ALL, FOCUS, sha, write
from alphamosaic.enhanced.ledger import Costs, Market, _execution
from alphamosaic.enhanced.reference import CANDIDATES, CONTROLS, PROTOCOL_ID, SPEC, total_return
from alphamosaic.enhanced.signals import feature_book, scores, signal_frame
from alphamosaic.mcp.jobs import JobManager
from alphamosaic.mcp.server import create_server
from alphamosaic.providers import market as router


def mini(monkeypatch: pytest.MonkeyPatch) -> Panel:
    dates = pd.bdate_range("2016-01-01", periods=170)
    x = np.arange(len(dates))
    tickers = ["AAA", "AAB", "CCC", "DDD"]
    closes = np.column_stack([10 + x, 25 + x, 80 + x * 0.1, 400 - x])
    p = Panel(
        dates,
        tickers,
        closes,
        np.ones_like(closes, dtype=bool),
        np.ones_like(closes, dtype=bool),
        {},
        {},
        300 + 3 * np.sin(x / 5) + x,
        dollar_volume=np.broadcast_to([14.0, 15.0, 19.0, 12.0], closes.shape).copy(),
        close=closes.copy(),
        spy_close=np.ones_like(x) * 100,
        spy_dollar_volume=np.ones_like(x) * 1e7,
        digest="SYNTHETIC",
    )
    monkeypatch.setattr(
        p,
        "eligible",
        lambda i: {
            s: SimpleNamespace(
                assets=100.0,
                income=10.0 + j,
                prior_income=8.0,
                cik=[10, 10, 12, 14][j],
                accession=str(j),
                known_at=dates[5],
            )
            for j, s in enumerate(tickers)
        },
    )
    monkeypatch.setattr(p, "identity_conflicts", lambda i: {"DDD"})
    monkeypatch.setattr(p, "sectors", lambda i: {})
    return p


def test_family_frozen() -> None:
    assert len(CANDIDATES) == 29 and len(CONTROLS) == 13 and len(set(ALL)) == 41
    assert set(FOCUS) <= set(ALL)
    assert {"core_quality", "earnings_core", "large_profit"} <= set(FOCUS)
    assert SPEC["lock"]["candidate"] == "core_quality"
    assert PROTOCOL_ID == "b2f16ab51d7e99c59994a2221188571c8eb6ad4ac84a5d599a589c1c5c57f939"


def test_features_only_as_of_and_one_class(monkeypatch: pytest.MonkeyPatch) -> None:
    p = mini(monkeypatch)
    with pytest.raises(ValueError, match="126"):
        signal_frame(p, 124)
    a = signal_frame(p, 125)
    assert a.index[a.chosen].tolist() == ["AAB", "CCC"]
    assert a.loc["DDD", "class_rule"] == "AMBIGUOUS_126D_CIK"
    assert float(a.loc["AAA", "trend"]) == pytest.approx(114 / 10 - 1)
    w = Allocator("core_quality").decide(p, 125, a, {})
    assert w == pytest.approx({"AAB": 0.4 / 30, "CCC": 0.4 / 30, "SPY": 0.6})
    p.prices[126:] *= 900
    pd.testing.assert_frame_equal(signal_frame(p, 125), a)
    p.dollar_volume[120, 0] = np.nan
    b = signal_frame(p, 125)
    assert b.index[b.chosen].tolist() == ["AAA", "CCC"]
    assert b.loc["AAA", "class_rule"] == "ID_FALLBACK"
    p.member[0, 0] = False
    assert "AAA" not in signal_frame(p, 125).index


def test_midrank_and_buffer() -> None:
    frame = pd.DataFrame(
        {k: [1.0, 1.0, 4.0, 8.0] for k in ["trend", "defensive", "roa", "change"]},
        index=pd.Index(["B", "A", "D", "C"]),
    )
    assert scores(frame, "core_quality").tolist() == pytest.approx([0.25, 0.25, 0.625, 0.875])
    values = pd.Series(np.arange(51.0, 0.0, -1), index=pd.Index([f"N{i:02}" for i in range(51)]))
    chosen = choose(values, {"N44", "N45", "N05"}, "core_quality")
    assert len(chosen) == 30 and chosen[:2] == ["N05", "N44"] and "N45" not in chosen
    assert "N44" not in choose(values, {"N44"}, "no_buffer")
    assert choose(scores(frame, "core_quality"), set(), "no_buffer") == ["C", "D", "A", "B"]


@pytest.mark.parametrize("n", [1, 7, 29, 30, 59])
def test_convex_projection_budget(n: int) -> None:
    rng = np.random.default_rng(375)
    for x in (rng.normal(size=n), np.ones(n), np.zeros(n)):
        for budget in (0.0, 0.01 * n, 0.0499 * n, 0.05 * n):
            w = _project(x, budget, 0.05)
            assert (
                min(w) >= 0 and max(w) <= 0.050000001 and sum(w) == pytest.approx(budget, abs=1e-10)
            )
            np.testing.assert_allclose(_project(w, budget, 0.05), w, atol=1e-10)
    with pytest.raises(ValueError, match="Infeasible"):
        _project(np.ones(n), n * 0.051, 0.05)


@pytest.mark.parametrize("rule", ["shrink_turnover", "risk_sample", "shrink_risk", "inverse_vol"])
def test_risk_budget_retains_cash(rule: str) -> None:
    rng = np.random.default_rng(42)
    r = rng.normal(size=(63, 30)) * 0.01
    r[:, 0] = r[:, 1]
    weights = risk_mix(r, r[:, 2], np.zeros(30), 0.4, rule)
    assert weights.sum() == pytest.approx(0.4) and max(weights) <= 0.05000001 and min(weights) >= 0


def test_execution_partial_lock_and_fees() -> None:
    # $60 cannot be sold. A $100 target must be scaled to the remaining $40 net of friction.
    q, fees, slip = _execution(
        np.array([60.0, 0.0]),
        np.array([0.0, 1.0]),
        np.array([2.0, 5.0]),
        100.0,
        np.array([False, True]),
        Costs(),
        None,
        None,
    )
    assert q[0] == 0 and q[1] == pytest.approx(40 / 5 / 1.0015)
    assert fees.sum() == pytest.approx(40 / 1.0015 * 0.001)
    assert slip.sum() == pytest.approx(40 / 1.0015 * 0.0005)
    q, _, _ = _execution(
        np.zeros(2),
        np.array([0.6, 0.4]),
        np.ones(2),
        100.0,
        np.array([True, True]),
        Costs(),
        np.array([0.0, 9000.0]),
        None,
    )
    np.testing.assert_allclose(q, [0.0, 9.0])
    with pytest.raises(ValueError, match="Invalid target"):
        _execution(
            np.zeros(1), np.array([1.01]), np.ones(1), 100.0, np.array([True]), Costs(), None, None
        )
    with pytest.raises(ValueError):
        Costs(total_bp=3, fee_bp=5)


def test_continuous_costed_book_gap_halt_and_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    p = mini(monkeypatch)
    i = 125
    frame = signal_frame(p, i)
    p.prices[i + 1 :, 1] = 100.0
    p.prices[i + 2 :, 1] = 110.0
    p.prices[i + 3 :, 1] = np.nan
    p.tradable[i + 3 :, 1] = False
    p.member[i + 3 :, 1] = False
    p.tradable[i + 1, 2] = False
    p.spy[i + 1 :] = 100.0
    m = Market(p, i + 2, i + 6, np.ones(5), {i: frame}, lambda x: None)
    book = m.run(Allocator("core_quality"), Costs(0, 0, initial=3000), folder=tmp_path / "case")
    assert book.daily.cash.iloc[0] == pytest.approx(1160)
    assert book.summary["unfilled"] == 1 and book.summary["unpriced_exits"] == 1
    assert book.summary["forced_exits"] == 1
    assert book.summary["ending_nav"] == pytest.approx(3004.0)
    assert np.prod(1 + book.returns) == pytest.approx(3004 / 3000)
    assert book.summary["cash_interest_or_residual"] == pytest.approx(0.0)
    loss = m.run(Allocator("core_quality"), Costs(0, 0, initial=3000, zero_recovery=True))
    assert loss.summary["ending_nav"] == pytest.approx(2960.0)
    assert loss.summary["cash_interest_or_residual"] == pytest.approx(0.0)
    spy = m.run(Allocator("SPY_BUY"), Costs())
    assert spy.summary["ending_nav"] == pytest.approx(100000 / 1.0015)
    assert np.prod(1 + spy.returns) == pytest.approx(1 / 1.0015)
    trades = pd.read_csv(tmp_path / "case" / "trades.csv.gz")
    assert set(trades.reason) == {"REBALANCE", "UNPRICED_LAST"}
    assert not trades[trades.symbol == "CCC"].shape[0]


def test_feature_cache_corruption_and_date_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = mini(monkeypatch)
    log: list[str] = []
    first = feature_book(p, [125, 132], tmp_path, log.append)
    again = feature_book(p, [125, 132], tmp_path, log.append)
    assert log[-1] == "Reading verified dated signals"
    pd.testing.assert_frame_equal(first[125], again[125])
    cache = next(tmp_path.glob("*.parquet"))
    cache.write_bytes(b"truncated")
    restored = feature_book(p, [125, 132], tmp_path, log.append)
    assert any("integrity" in s for s in log)
    assert any(f.read_bytes() == b"truncated" for f in tmp_path.glob("*.damaged"))
    pd.testing.assert_frame_equal(first[132], restored[132])
    feature_book(p, [125], tmp_path, log.append)
    assert len(list(tmp_path.glob("*.parquet"))) == 2


def test_verified_reference_refuses_changed_bytes(tmp_path: Path) -> None:
    days = pd.bdate_range("2020-01-02", periods=3)
    with pytest.raises(ValueError, match="Missing pinned"):
        total_return(tmp_path, days)
    (tmp_path / "sptr.json").write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="Revised"):
        total_return(tmp_path, days)


def test_archive_guards_lease_and_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    data = tmp_path / "data"
    data.mkdir()
    runs = store.Experiments(home)
    monkeypatch.delenv("ALPHAMOSAIC_ARCHIVE", raising=False)
    with pytest.raises(ValueError, match="LocalData"):
        runs.execute()
    for bad in ("../etc", "." * 32, "/outside", "b" * 33, "xx", "A" * 32):
        with pytest.raises(ValueError):
            runs.directory(bad)
    monkeypatch.setenv("ALPHAMOSAIC_ARCHIVE", "relative")
    with pytest.raises(ValueError, match="absolute"):
        runs.execute()
    monkeypatch.setenv("ALPHAMOSAIC_ARCHIVE", str(tmp_path))
    with pytest.raises(ValueError, match="read-only"):
        runs.execute()
    monkeypatch.setenv("ALPHAMOSAIC_ARCHIVE", str(data))
    with runs._lease(), pytest.raises(ValueError, match="already running"):
        runs.execute()
    result = runs.execute(cancelled=lambda: True)
    key = result["run_id"]
    assert runs.list()[0]["status"] == result["status"] == "CANCELLED"
    assert runs.cancel(key)["status"] == "NOT_RUNNING"
    with pytest.raises(ValueError, match="mode changed"):
        runs.execute(full=True, resume=key)
    assert runs.execute(resume=key, cancelled=lambda: True)["run_id"] == key
    path = runs.directory(key)
    write(path / "progress.json", {"status": "RUNNING"})
    assert runs.list()[0]["status"] == "INTERRUPTED"
    write(path / "sha256.json", {})
    with pytest.raises(ValueError, match="immutable"):
        runs.execute(resume=key)
    with pytest.raises(ValueError, match="Incomplete"):
        runs.read(key)
    write(path / "sha256.json", {"result.json": sha(path / "progress.json")})
    with pytest.raises(ValueError, match="Incomplete"):
        runs.read(key)


def test_wait_cancel_respects_shared_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    watch = StudyProgress(lambda s: watch.cancel())
    provider = router.MarketDataProvider(tmp_path, source="market_history_extended")
    provider.progress = watch
    monkeypatch.setattr(router, "_NEXT_PREVIEW", time.monotonic() + 25)
    monkeypatch.setattr(
        provider, "_read", lambda *a, **kw: pytest.fail("wait cancelled before network")
    )
    with pytest.raises(InterruptedStudy):
        provider._dated_preview("https://example.invalid")
    assert watch.cancelled and not router._PREVIEW_LOCK.locked()


def test_monitor_persists_cancellation(tmp_path: Path) -> None:
    watch = StudyProgress()
    ready = threading.Event()
    jobs = JobManager(home=tmp_path)

    def task() -> None:
        ready.set()
        watch.pause(30)

    try:
        i = jobs.submit(task, key="same", progress=watch)
        assert ready.wait(1) and jobs.submit(task, key="same") == i
        assert jobs.status(i)["status"] == "RUNNING"
        assert jobs.cancel(i)["status"] == "CANCEL_REQUESTED"
        for _ in range(200):
            if jobs.status(i)["status"] == "CANCELLED":
                break
            time.sleep(0.01)
        assert jobs.status(i)["status"] == "CANCELLED"
    finally:
        watch.cancel()
        jobs.close()
    after = JobManager(home=tmp_path)
    assert after.status(i)["status"] == "CANCELLED"
    after.close()


async def test_agent_archive_inputs_and_cooperative_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ALPHAMOSAIC_ARCHIVE", raising=False)
    service = ApplicationService(tmp_path / "work")
    assert {r["name"] for r in service.archive_strategies()} == set(CANDIDATES + CONTROLS)
    server = create_server(service, profile="agent")
    async with connection(server) as client:
        for bad in (
            {"symbols": ["AAPL"]},
            {"freeze": True},
            {"fee_bps": 1},
            {"extended": True},
            {"resume_archive": "../"},
            {"strategy": "sp500_archive_full"},
        ):
            resp = await call(client, "research_start", **{"strategy": "sp500_archive", **bad})
            assert resp["status"] == "INVALID_INPUT"
        dataset = tmp_path / "data"
        dataset.mkdir()
        monkeypatch.setenv("ALPHAMOSAIC_ARCHIVE", str(dataset))

        def delayed(root: Path, cache: Path, notify: Any) -> None:
            for _ in range(300):
                notify("checking")
                time.sleep(0.01)
            pytest.fail("job did not cancel")

        monkeypatch.setattr(store, "load", delayed)
        queued = await call(client, "research_start", strategy="sp500_archive")
        async with asyncio.timeout(15):
            while True:
                response = await call(client, "research_status", job_id=queued["job_id"])
                if response.get("progress") == "checking":
                    break
                await asyncio.sleep(0.01)
            assert (await call(client, "research_start", strategy="sp500_archive"))[
                "job_id"
            ] == queued["job_id"]
            result = await call(client, "cancel_queued_job", job_id=queued["job_id"])
            assert result["status"] == "CANCEL_REQUESTED"
            while (await call(client, "research_status", job_id=queued["job_id"]))[
                "status"
            ] != "CANCELLED":
                await asyncio.sleep(0.01)
        receipt = await call(client, "research_recall")
        assert receipt["archive_runs"][0]["status"] == "CANCELLED"
        assert not (service.home / "paper").exists()
        assert not list(dataset.iterdir())
