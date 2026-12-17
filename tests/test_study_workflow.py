"""Shared snapshots, paper isolation, recoverable reports, and runtime configuration."""

import json
from collections import Counter
from pathlib import Path

import exchange_calendars as xcals
import pytest
from test_opportunity_pipeline import FixtureProvider
from typer.testing import CliRunner

from alphamosaic.cli.app import app
from alphamosaic.core.contracts import DataBatch, Status
from alphamosaic.core.service import ApplicationService
from alphamosaic.core.settings import Settings
from alphamosaic.screening.scanner import CandidateRanker


class CountingHistory(FixtureProvider):
    def __init__(self):
        super().__init__()
        self.calls: list[str] = []

    def history(self, symbol, start, end):
        self.calls.append(symbol)
        if symbol == "BAD":
            raise TimeoutError("upstream timeout")
        batch = super().history(symbol, start, end)
        if symbol == "WRONG":
            return super().history("AAA", start, end)
        calendar = xcals.get_calendar("XNYS")
        bars = [bar.model_copy(update={"observed_at": calendar.session_close(bar.session).to_pydatetime()}) for bar in batch.bars]
        return batch.model_copy(update={"bars": bars})


def test_record_retrieval_preserves_the_original_failure(tmp_path: Path) -> None:
    import time

    from alphamosaic.mcp.jobs import JobManager

    manager = JobManager(home=tmp_path)
    try:
        receipt = manager.submit(lambda: {"status": "FAILED", "attempts": 1}, returns_record=True)
        deadline = time.monotonic() + 3
        state = manager.status(receipt)
        while state["status"] in {"RUNNING", "QUEUED"} and time.monotonic() < deadline:
            time.sleep(0.01)
            state = manager.status(receipt)
        assert state["status"] == "READY"
        assert state["result"] == {"status": "FAILED", "attempts": 1}
    finally:
        manager.close()


def test_one_snapshot_and_verified_bundle(tmp_path: Path) -> None:
    provider = CountingHistory()
    service = ApplicationService(tmp_path, provider)
    result = service.study(["aaa", "BBB", "AAA"], top=1, freeze=True)
    assert Counter(provider.calls) == Counter(["AAA", "BBB", "SPY", "QQQM"])
    assert result["acceptance"] == "FIXTURE"
    assert result["status"] == "COMPLETED"
    assert result["portfolio"]["symbols"] == result["strategy"]["symbols"] == ["AAA", "BBB"]
    assert result["strategy"]["cutoff"] == result["cutoff"] == result["portfolio"]["cutoff"]
    assert result["strategy"]["result"]["walk_forward"]["reason"] == "INSUFFICIENT_OOS_SAMPLE"
    assert len(result["ranking"]) == len(result["research"]) == 1
    assert result["frozen_signal_ids"] == []
    assert result["broker_enabled"] is False
    run = result["run_id"]
    assert service.study_report(run) == result
    root = tmp_path / "reports" / run
    assert json.loads((root / "report.json").read_bytes())["contract"]["synthetic_data"]
    assert (root / "study.md").read_text(encoding="utf-8").startswith("# AlphaMosaic")
    assert "equity" in json.loads((root / "replay.json").read_bytes())
    (root / "replay.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        service.study_report(run)
    with pytest.raises(ValueError, match="invalid run"):
        service.study_report("../" + run)
    assert len(provider.calls) == 4


def test_failed_holding_never_dropped_from_strategy(tmp_path: Path) -> None:
    service = ApplicationService(tmp_path, CountingHistory())
    result = service.study(["AAA", "BAD"])
    assert result["status"] == "DEGRADED"
    assert result["strategy"]["provider_failures"] == {"BAD": "TIMEOUT"}
    assert "result" not in result["strategy"]
    assert result["portfolio"]["status"] == "BLOCKED"
    assert result["ranking"][0]["ticker"] == "AAA"
    assert service.analyze("WRONG")["snapshot"] is None
    comparison = service.compare(["AAA", "WRONG"])
    assert comparison["status"] == "DEGRADED"
    assert "WRONG_REQUESTED_SYMBOL" in comparison["exclusions"]["WRONG"]
    assert service.study(["AAA"])["status"] == "COMPLETED"


def test_no_results_and_no_synthetic_success(tmp_path: Path) -> None:
    class Unavailable(CountingHistory):
        def history(self, symbol, start, end):
            return DataBatch(status=Status.UNAVAILABLE, evidence=[])

    service = ApplicationService(tmp_path, Unavailable())
    result = service.study(["AAA"])
    assert result["status"] == "EMPTY" and result["acceptance"] == "MISSING"
    assert result["ranking"] == [] and not result["strategy"].get("result")
    assert service.research_portfolio(["AAA"])["status"] == "DEGRADED"


def test_ranking_penalizes_missing_instead_of_renormalizing() -> None:
    ranked = CandidateRanker().rank({"A": {"momentum_63d": 0.5},
                                     "B": {"momentum_63d": 0.5, "trend_20_60": 0.1},
                                     "C": {"momentum_63d": None}})
    assert [key for key, _ in ranked] == ["B", "A"]
    assert ranked[0][1] - ranked[1][1] == pytest.approx(0.15)


def test_config_profileless_worker_and_precedence(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "test.toml"
    path.write_text('home = "run dir"\n[market]\nsource = "market_history"\ntimeout = 4\n')
    monkeypatch.setenv("ALPHAMOSAIC_CONFIG", str(path))
    monkeypatch.delenv("ALPHAMOSAIC_HOME", raising=False)
    monkeypatch.setenv("ALPHAMOSAIC_TIMEOUT", "7")
    assert Settings.load().home == tmp_path / "run dir"
    assert Settings.load().market.timeout == 7
    monkeypatch.setenv("ALPHAMOSAIC_HOME", str(tmp_path / "custom"))
    assert Settings.load().home == tmp_path / "custom"
    assert Settings.load(tmp_path).home == tmp_path
    monkeypatch.setenv("ALPHAMOSAIC_TIMEOUT", "nan")
    with pytest.raises(ValueError, match="market.timeout"):
        Settings.load()
    monkeypatch.delenv("ALPHAMOSAIC_TIMEOUT")
    monkeypatch.delenv("ALPHAMOSAIC_CONFIG")
    monkeypatch.delenv("ALPHAMOSAIC_HOME")
    monkeypatch.setattr(Path, "home", lambda: pytest.fail("profile access in an isolated worker"))
    assert Settings.load(tmp_path).home == tmp_path


def test_cli_and_service_retrieve_identical_summary(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ALPHAMOSAIC_HOME", str(tmp_path))
    service = ApplicationService(tmp_path, CountingHistory())
    monkeypatch.setattr("alphamosaic.cli.app.ApplicationService", lambda: service)
    runner = CliRunner()
    result = runner.invoke(app, ["study", "AAA,BBB"])
    assert result.exit_code == 0, result.exception
    summary = json.loads(result.stdout)
    assert Path(summary["report"]).exists()
    saved = runner.invoke(app, ["study-report", summary["run_id"]])
    assert json.loads(saved.stdout) == service.study_report(summary["run_id"])
    assert runner.invoke(app, ["study", "AAA,BAD"]).exit_code == 2
    assert runner.invoke(app, ["backtest", "BAD"]).exit_code == 2
    assert runner.invoke(app, ["compare", "AAA,aaa"]).exit_code == 2
