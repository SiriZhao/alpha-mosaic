"""Host-facing separation, saved evidence integrity and reproducible cross-catalog handoff."""

import asyncio
import hashlib
import json

import pytest
from test_agent_profile import call, connection, run_study
from test_study_workflow import CountingHistory
from typer.testing import CliRunner

from alphamosaic.cli.app import app
from alphamosaic.core.service import ApplicationService
from alphamosaic.core.verified_studies import compare
from alphamosaic.mcp.server import Profile, create_server


async def test_new_servers_have_disjoint_catalogs_and_no_external_model_tools(tmp_path):
    service = ApplicationService(tmp_path)
    names = set()
    sizes: dict[Profile, int] = {"agent": 10, "evidence": 4, "lab": 14}
    for profile, count in sizes.items():
        async with connection(create_server(service, profile=profile)) as client:
            tools = (await client.list_tools()).tools
            assert len(tools) == count
            for tool in tools:
                assert tool.name not in names and tool.description and tool.annotations
                assert tool.annotations.destructive_hint is False
                names.add(tool.name)
                if profile == "evidence":
                    assert tool.annotations.read_only_hint and tool.annotations.idempotent_hint
                    assert not tool.annotations.open_world_hint
                assert not set(tool.input_schema["properties"]) & {"path", "command", "token", "credentials"}
            if profile == "lab":
                by_name = {item.name: item for item in tools}
                save = by_name["plan_research"]
                execute = by_name["run_research_plan"]
                assert save.annotations and execute.annotations and save.description and execute.description
                assert not save.annotations.read_only_hint and not execute.annotations.read_only_hint
                assert "new plan_id" in save.description and "design-only" in save.description
                assert "existing plan_id" in execute.description and "lab_job_status" in execute.description
                assert (await call(client, "research_plans"))["plans"] == []
                assert (await call(client, "research_strategies"))["strategies"]
                assert not (await client.call_tool("research_datasets", {})).is_error
                assert not (await client.call_tool("research_experiments", {})).is_error
                for tool in ("research_plan_status", "research_plan_report"):
                    assert (await call(client, tool, plan_id="a" * 32))["status"] == "MISSING"
                unknown = await call(client, "compare_research_experiments", experiment_ids=["a" * 32])
                assert unknown["status"] == "MISSING"
                assert not list(tmp_path.iterdir())
            if profile == "evidence":
                assert (await call(client, "verify_study", run_id="0" * 32))["status"] == "MISSING"
                assert (await call(client, "verify_study", run_id="../1"))["status"] == "INVALID_INPUT"
                assert (await call(client, "archive_registry"))["strategies"] == service.archive_strategies()
                calendar = await call(client, "forward_calendar")
                assert calendar["automatic_unlock"] is calendar["returns_viewed"] is False
                assert calendar["candidate"] == "core_quality"
                assert not list(tmp_path.iterdir())
    assert "submit_agent_research" not in names
    assert len(names) == 28


async def test_three_servers_reuse_saved_snapshot_and_isolated_job_receipts(tmp_path):
    provider = CountingHistory()
    async with connection(create_server(ApplicationService(tmp_path, provider), profile="agent")) as client:
        result = await run_study(client, symbols=["AAA", "BBB"], top=2)
    key = result["run_id"]
    market_job = result["job_id"]
    calls = list(provider.calls)
    folder = tmp_path / "reports" / key
    original = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.iterdir()}
    async with connection(create_server(ApplicationService(tmp_path, provider), profile="evidence")) as client:
        receipt = await call(client, "verify_study", run_id=key)
        assert receipt["acceptance"] == "FIXTURE" and receipt["status"] == "READY"
        assert receipt["cutoff"] == result["cutoff"] and receipt["kind"] == "MARKET"
        assert receipt["universe"] == ["AAA", "BBB"] and receipt["alpha_status"] == "NO_DEMONSTRATED_ALPHA"
        assert str(tmp_path) not in json.dumps(receipt)
    async with connection(create_server(ApplicationService(tmp_path, provider), profile="lab")) as client:
        assert (await call(client, "lab_job_status", job_id=market_job))["status"] == "FAILED"
        registered = await call(client, "register_study_dataset", run_id=key)
        assert registered["acceptance"] == "FIXTURE" and registered["status"] == "READY", registered
        assert registered["mode"] == "RECONSTRUCTED_DIAGNOSTIC" and registered["symbols"] == ["AAA", "BBB"]
        assert registered == await call(client, "register_study_dataset", run_id=key)
        assert registered["cutoff"] == result["cutoff"] and registered["benchmark"] == "SPY"
        data = ApplicationService(tmp_path).experiment_runner().datasets.load(registered["dataset_id"])
        assert set(data.bars) == {"AAA", "BBB", "SPY"}
        assert not data.historical_universe_verified and not data.corporate_actions_complete
        assert not data.annual_filings
        cfg = {
            "dataset_id": registered["dataset_id"], "question": "Does the fixed test basket reconcile?",
            "symbols": ["AAA", "BBB"], "strategies": ["buy_and_hold"], "cost_scenarios": ["realistic"],
        }
        plan = await call(client, "plan_research", config=cfg)
        assert plan["frozen"] and not plan["automatic_promotion"]
        pid = plan["plan_id"]
        frozen = await call(client, "research_plan_status", plan_id=pid)
        assert frozen["status"] == "FROZEN" and frozen["events"] == []
        assert frozen["plan"]["plan_id"] == pid
        assert frozen["plan"]["request"]["dataset_id"] == registered["dataset_id"]
        plans = (await call(client, "research_plans"))["plans"]
        assert [item["plan_id"] for item in plans] == [pid]
        started = await call(client, "run_research_plan", plan_id=pid)
        assert started["status"] == "READY" and "lab_job_status" in started["message"]
        assert started["job_id"] not in {market_job, key, pid}
        assert "result" not in started
        async with asyncio.timeout(75):
            while True:
                state = await call(client, "lab_job_status", job_id=started["job_id"])
                if state["status"] not in {"RUNNING", "QUEUED"}:
                    break
                await asyncio.sleep(0.08)
        assert state["status"] == "READY", state.get("diagnostics")
        assert state["job_id"] == started["job_id"]
        assert state["result"]["status"] == "COMPLETED"
        assert state["result"]["plan"]["plan_id"] == pid
        result = await call(client, "research_plan_report", plan_id=pid)
        assert result["plan_id"] == pid and result["trials_dispatched"] == 1
        assert (await call(client, "research_plans"))["plans"] == plans
        assert result["status"] == "COMPLETED" and result["trials_attempted"] == 1
        assert not result["automatic_promotion"] and not result["broker_enabled"]
    async with connection(create_server(ApplicationService(tmp_path, provider), profile="lab")) as client:
        restored = await call(client, "lab_job_status", job_id=started["job_id"])
        assert restored["status"] == "READY"
    assert calls == provider.calls
    assert original == {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.iterdir()}
    assert not (tmp_path / "paper").exists()


def test_invalid_corrupted_incomplete_or_ambiguous_inputs_never_register(tmp_path):
    service = ApplicationService(tmp_path, CountingHistory())
    assert service.register_study_dataset("../x")["status"] == "INVALID_INPUT"
    assert service.register_study_dataset("a" * 32)["status"] == "MISSING"
    incomplete = service.study(["BAD"])["run_id"]
    assert service.register_study_dataset(incomplete)["status"] == "BLOCKED"
    key = service.study(["AAA"])["run_id"]
    folder = tmp_path / "reports" / key
    (folder / "report.json").write_text("{}", "utf-8")
    assert service.verify_study(key)["status"] == "DEGRADED"
    assert service.register_study_dataset(key)["status"] == "BLOCKED"
    assert service.compare_studies([key, incomplete])["status"] == "BLOCKED"
    archived = tmp_path / "archive-studies" / key
    archived.mkdir(parents=True)
    assert service.verify_study(key)["status"] == "DEGRADED"
    assert service.register_study_dataset(key)["status"] == "BLOCKED"
    assert not (tmp_path / "datasets").exists()


def test_mismatched_or_missing_studies_never_yield_deltas(tmp_path, monkeypatch):
    service = ApplicationService(tmp_path, CountingHistory())
    a = service.study(["AAA", "BBB"])["run_id"]
    b = service.study(["AAA"], fee_bps=20)["run_id"]
    for ids in ([a], [a, a], [a, "../x"], [str(n) * 32 for n in range(6)]):
        assert service.compare_studies(ids)["status"] == "INVALID_INPUT"
    mismatched = service.compare_studies([a, b])
    assert not mismatched["comparable"] and mismatched["deltas"] is None
    assert {"input_digest", "costs", "universe"} <= set(mismatched["differences"])
    left = service.verify_study(a)
    right = {**left, "run_id": b, "metrics": {**left["metrics"], "cagr": left["metrics"]["cagr"] + .01}}
    matched = compare([left, right])
    assert matched["comparable"]
    for field in ("source_sha256", "runtime_digest"):
        assert len(left[field]) == 64
        assert field in compare([left, {**right, field: "0" * 64}])["differences"]
        assert not compare([{**left, field: None}, {**right, field: None}])["comparable"]
    assert matched["deltas"][0]["minus_reference"]["cagr"] == pytest.approx(.01)
    assert compare([left, {**right, "study_status": "DEGRADED"}])["deltas"] is None
    assert compare([left, {**right, "acceptance": "REAL_DATA"}])["deltas"] is None
    monkeypatch.setenv("ALPHAMOSAIC_HOME", str(tmp_path))
    runner = CliRunner()
    result = runner.invoke(app, ["verify-study", a])
    assert result.exit_code == 0 and json.loads(result.stdout) == left
    result = runner.invoke(app, ["compare-studies", a, b])
    assert result.exit_code == 2 and json.loads(result.stdout) == mismatched


@pytest.mark.parametrize("flags", [["--profile", "lab", "--http"], ["--profile", "evidence", "--http"],
                                   ["--profile", "full", "--agent"], ["--profile", "unsafe"]])
def test_cli_rejects_implicit_profile_widening(flags):
    assert CliRunner().invoke(app, ["mcp", "serve", *flags]).exit_code == 2
