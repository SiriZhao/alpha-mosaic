"""Causal issuer selection, fail-closed publication joins, immutable observation boundaries."""

from datetime import UTC, date, datetime, timedelta

import exchange_calendars as xcals
import numpy as np
import pytest
from test_backtesting import dataset, replay
from test_study_workflow import CountingHistory

from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.backtesting.replay import validate_dataset
from alphamosaic.backtesting.selection import midranks, select
from alphamosaic.backtesting.strategies import StrategyRegistry
from alphamosaic.core.contracts import AnnualFiling, CompanyFundamentals, DataQuality
from alphamosaic.core.service import ApplicationService
from alphamosaic.evaluation.validation import walk_forward
from alphamosaic.providers.market import MarketDataProvider
from alphamosaic.providers.sec_edgar import annual_history

UTC_DAY = datetime(2022, 6, 2, 4, tzinfo=UTC)


def filing(symbol="AAA", **kwargs):
    fields = dict(
        symbol=symbol,
        cik=1 if symbol == "AAA" else 2,
        accession="0000000001-22-000001" if symbol == "AAA" else "0000000002-22-000001",
        period=date(2021, 12, 31),
        prior_period=date(2020, 12, 31),
        filed=date(2022, 6, 1),
        retrieved_at=UTC_DAY,
        income=10.0,
        assets=100.0,
        prior_income=7.0,
        source="FIXTURE",
    )
    return AnnualFiling(**{**fields, **kwargs})


@pytest.mark.parametrize(
    "extra",
    [
        {"assets": 0},
        {"income": True},
        {"prior_income": float("nan")},
        {"period": date(2023, 1, 1)},
        {"prior_period": date(2021, 3, 1)},
        {"accepted_at": datetime(2022, 6, 2, 5, tzinfo=UTC)},
        {"retrieved_at": UTC_DAY.replace(tzinfo=None)},
        {"retrieved_at": UTC_DAY - timedelta(seconds=1)},
        {"accession": "123"},
        {"source": "MODEL_INFERENCE"},
        {"cik": 0},
        {"accepted_at": datetime(2021, 3, 1, tzinfo=UTC)},
    ],
)
def test_reject_malformed_filings(extra):
    with pytest.raises(ValueError):
        filing(**extra)


def test_only_explicit_filing_studies_request_facts_and_preserve_the_price_route(
    tmp_path, monkeypatch
):
    svc = ApplicationService(tmp_path, fundamentals=False, extended=True)
    assert svc._for_selector("price_strength") is svc
    prepared = svc._for_selector("earnings_core")
    assert isinstance(prepared.provider, MarketDataProvider) and prepared.provider.fundamentals
    assert prepared.settings.market.source == "market_history_extended"
    assert prepared._for_selector("earnings_core") is prepared
    assert isinstance(svc.provider, MarketDataProvider) and not svc.provider.fundamentals
    injected = ApplicationService(tmp_path, provider=CountingHistory())
    assert injected._for_selector("filing_strength") is injected
    requested = []

    def observe(provider, symbol, start, end):
        requested.append((provider.fundamentals, symbol))
        return CountingHistory().history(symbol, start, end)

    monkeypatch.setattr(MarketDataProvider, "history", observe)
    assert svc.run_backtest("AAA,BBB", "filing_strength")["status"] == "BLOCKED"
    assert {symbol for enabled, symbol in requested if enabled} >= {"AAA", "BBB"}
    assert not svc.provider.fundamentals


def test_standalone_allocations_do_not_substitute_price_when_filings_are_missing():
    data = dataset(130)
    at = data.bars["AAA"][-1].known_at
    for name in ("filing_strength", "earnings_core"):
        rule = StrategyRegistry().get(name)
        assert not rule.allocation(data.bars, [], at, ReplayConfig()).weights
        with pytest.raises(ValueError, match="NO_ELIGIBLE_10K_HISTORY"):
            replay(data, name)


def test_original_accession_and_comparative_period_only():
    src = filing()
    common = {
        "form": "10-K",
        "fp": "FY",
        "accn": src.accession,
        "filed": str(src.filed),
        "end": str(src.period),
    }
    profit = [
        {**common, "start": "2021-01-01", "val": 10},
        {**common, "start": "2020-01-01", "end": "2020-12-31", "val": 7},
        {**common, "form": "10-K/A", "start": "2021-01-01", "val": 90},
        {**common, "start": "2021-10-01", "val": 22},
        {**common, "start": "2021-01-01", "val": True},
    ]
    gaap = {
        "NetIncomeLoss": {"units": {"USD": profit}},
        "Assets": {"units": {"USD": [{**common, "val": 100}]}},
    }
    read = lambda: annual_history("AAA", 1, gaap, UTC_DAY, UTC_DAY)  # noqa: E731
    assert read() == [src.model_copy(update={"source": "SEC_COMPANYFACTS"})]
    assert not annual_history("AAA", 1, gaap, UTC_DAY - timedelta(seconds=1), UTC_DAY)
    profit[1]["accn"] = "0000000001-23-000001"
    assert not read()
    profit[1]["accn"] = src.accession
    profit.append({**profit[0], "val": 11})
    assert not read()


def test_exact_availability_expiry_aliases_and_tied_ranks():
    values = np.array([[1, 2], [1, 0], [4, 2]])
    assert midranks(values) == pytest.approx(np.array([[-1, 1], [-1, -2], [2, 1]]) / 3)
    prices = {"BBB": [80.0] * 126, "AAA": [90.0] * 126, "CCC": [1.0] * 125}
    rows = [filing(), filing("BBB", income=20.0, prior_income=12.0)]
    assert rows[0].known_at == UTC_DAY

    def rank(at, items=rows):
        return select(prices, items, at, ReplayConfig(max_single_weight=0.4), "filing_strength")

    assert not rank(UTC_DAY - timedelta(microseconds=1)).target.weights
    assert rank(UTC_DAY).target.weights == {"BBB": 0.4}
    assert rank(UTC_DAY).excluded == {"CCC": "NEED_126_CONSECUTIVE_CLOSES"}
    assert not rank(UTC_DAY + timedelta(days=501)).target.weights
    assert not rank(UTC_DAY, [*rows, filing(cik=3)]).target.weights
    assert not rank(UTC_DAY, []).target.weights
    assert not rank(UTC_DAY, [rows[0]]).target.weights
    assert set(rank(UTC_DAY).target.evidence_ids) == {r.accession for r in rows}
    winter = filing(filed=date(2022, 1, 26))
    assert winter.known_at == datetime(2022, 1, 27, 5, tzinfo=UTC)


@pytest.mark.parametrize("name", ["filing_strength", "earnings_core"])
def test_retention_only_uses_eligible_targets_and_respects_position_limits(name):
    closes = {s: [100.0] * 126 for s in ("AAA", "BBB", "CCC", "DDD")}
    reports = [
        filing(s, cik=i, accession=f"{i:010d}-22-000001", income=20.0 - i)
        for i, s in enumerate(closes, 1)
    ]
    config = ReplayConfig(max_single_weight=0.3)
    prior = ("CCC", "DDD", "XXX")
    selected = select(closes, reports, UTC_DAY, config, name + "_buffer", prior_target=prior)
    assert selected.target.weights == {"CCC": 0.3, "AAA": 0.3}
    assert selected.report()["buffer"]["retained"] == ["CCC"]
    plain = select(closes, reports, UTC_DAY, config, name, prior_target=prior)
    assert plain.target.weights == {"BBB": 0.3, "AAA": 0.3}
    limited = select(closes, reports[:2], UTC_DAY, config, name + "_buffer", prior_target=prior)
    assert limited.target.weights == {"AAA": 0.3}


def test_skip_latest_month_and_avoid_future_filings():
    a = [100.0] * 126
    b = [110.0] * 126
    b[-22] = 121.0
    a[-21:] = [1000.0] * 21
    pick = select({"AAA": a, "BBB": b}, [], UTC_DAY, ReplayConfig(), "price_strength")
    assert pick.target.weights == {"BBB": 1.0}
    assert pick.ranked[0]["momentum_125_skip_21"] == pytest.approx(0.1)
    future = filing(filed=date(2022, 7, 1), retrieved_at=UTC_DAY + timedelta(days=50))
    assert select(
        {"AAA": a, "BBB": b}, [future, filing("BBB")], UTC_DAY, ReplayConfig(), "filing_strength"
    ).excluded == {"AAA": "NO_ELIGIBLE_10K"}
    with pytest.raises(ValueError, match="finite"):
        select({"A": [1.0] * 125 + [np.inf]}, [], UTC_DAY, ReplayConfig(), "price_strength")


def test_typed_replay_filing_and_calendar_boundaries():
    raw = dataset(300)
    docs = [filing(), filing("BBB", income=20.0, prior_income=12.0)]
    data = raw.model_copy(update={"annual_filings": docs})
    result = replay(data, "filing_strength")
    assert result.acceptance == "FIXTURE" and {fill.symbol for fill in result.fills} == {"BBB"}
    assert all(
        s.generated_at >= UTC_DAY and len(s.evidence_ids) == 2 for s in result.signals if s.weights
    )
    assert all(not s.weights for s in result.signals if s.generated_at < UTC_DAY)
    wf = walk_forward(data, ReplayConfig(), "filing_strength")
    assert wf["folds_with_fills"] == 2 and wf["same_universe_control"]["status"] == "COMPUTED"
    with pytest.raises(ValueError, match="126"):
        walk_forward(data, ReplayConfig(), "price_strength", train_sessions=100)
    with pytest.raises(ValueError, match="NO_ELIGIBLE"):
        replay(raw, "filing_strength")
    for row in (
        filing("CCC"),
        filing(source="SEC_FSDS"),
        filing(retrieved_at=raw.cutoff + timedelta(seconds=1)),
    ):
        with pytest.raises(ValueError, match="filing"):
            validate_dataset(raw.model_copy(update={"annual_filings": [row]}))
    with pytest.raises(ValueError, match="duplicate"):
        validate_dataset(raw.model_copy(update={"annual_filings": [docs[0], docs[0]]}))


class FilingHistory(CountingHistory):
    def __init__(self):
        super().__init__()
        cal = xcals.get_calendar("XNYS")
        end = self.sessions[-1]
        self.sessions = [
            d.date() for d in cal.sessions_in_range(end - timedelta(days=560), end)[-315:]
        ]

    def history(self, symbol, start, end):
        batch = super().history(symbol, start, end)
        if symbol not in {"AAA", "BBB"}:
            return batch
        filed = self.sessions[90]
        period = filed - timedelta(days=64)
        row = filing(
            symbol,
            filed=filed,
            period=period,
            prior_period=period - timedelta(days=365),
            retrieved_at=self.now,
            income=30.0 if symbol == "BBB" else 2.0,
        )
        facts = CompanyFundamentals(
            symbol=symbol,
            source="fixture",
            source_url="https://example.invalid",
            observed_at=self.now,
            as_of=self.now,
            known_at=row.known_at,
            currency="USD",
            data_quality=DataQuality.FIXTURE,
            adjustment_policy="NOT_APPLICABLE",
            provenance={"cik": str(row.cik)},
            license_scope="test only",
            annual_filings=[row],
        )
        return batch.model_copy(update={"fundamentals": facts})


async def test_study_cli_mcp_dated_replay_without_io(tmp_path, monkeypatch):
    from test_agent_profile import call, connection
    from typer.testing import CliRunner

    from alphamosaic.cli.app import app
    from alphamosaic.mcp.server import create_server

    provider = FilingHistory()
    svc = ApplicationService(tmp_path, provider)
    study = svc.study(["AAA", "BBB", "CCC"], strategy="filing_strength", freeze=True)
    run_id = study["run_id"]
    assert study["acceptance"] == "FIXTURE" and study["status"] == "COMPLETED"
    assert study["selection_forward"]["status"] == "NOT_FROZEN" and not study["frozen_signal_ids"]
    assert study["selection"]["weights"] == {"BBB": 1}
    assert study["selection"]["excluded"] == {"CCC": "NO_ELIGIBLE_10K"}
    assert svc.study_report(run_id) == study
    assert not (tmp_path / "paper").exists()
    scenario = svc.research_scenario(run_id, "price_strength")
    assert scenario["status"] == "READY"
    async with connection(create_server(svc, profile="agent")) as c:
        view = await call(c, "research_evidence", run_id=run_id, section="selection")
        assert view["selection"] == study["selection"]
        assert (await call(c, "research_evidence", run_id=run_id, section="forward"))[
            "status"
        ] == "NOT_FROZEN"
        assert (
            await call(
                c, "research_evidence", run_id=run_id, section="forward", followup_run_id="../oops"
            )
        )["status"] == "INVALID_INPUT"
        assert (
            await call(c, "research_scenario", run_id=run_id, strategy="price_strength")
        ) == scenario
    monkeypatch.setenv("ALPHAMOSAIC_HOME", str(tmp_path))
    runner = CliRunner()
    assert runner.invoke(app, ["study-forward", run_id]).exit_code == 2
    assert len(provider.calls) == 5
    (svc.store.root / run_id / "study.json").write_text("{}", encoding="utf-8")
    assert svc.selection_forward(run_id)["status"] == "BLOCKED"


def test_current_buffer_and_scenario_use_last_target_of_the_same_snapshot(tmp_path):
    svc = ApplicationService(tmp_path, FilingHistory())
    study = svc.study(["AAA", "BBB", "CCC"], strategy="earnings_core_buffer")
    assert study["status"] == "COMPLETED"
    buffer = study["selection"]["buffer"]
    assert buffer["prior_target"] == buffer["retained"] == ["BBB"]
    assert buffer["basis"] == "PREVIOUS_TARGET_NOT_FILLS"
    scenario = svc.research_scenario(study["run_id"], "earnings_core")
    assert scenario["status"] == "READY"
    assert scenario["delta"]["turnover"] == pytest.approx(
        scenario["scenario"]["turnover"] - scenario["baseline"]["turnover"]
    )
    assert svc.study_report(study["run_id"]) == study


def test_missing_filings_have_no_price_fallback(tmp_path):
    provider = CountingHistory()
    provider.sessions = FilingHistory().sessions
    svc = ApplicationService(tmp_path, provider)
    study = svc.study(["AAA", "BBB"], strategy="price_strength")
    alternative = svc.research_scenario(study["run_id"], "filing_strength")
    assert alternative["status"] == "DEGRADED" and alternative["delta"] is None
    assert "NEED_TWO_DATED_10K_HISTORIES" in alternative["scenario"]["diagnostics"]
    assert not study["freeze_requested"]
