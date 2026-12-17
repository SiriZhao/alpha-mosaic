"""SDK handshake and actual tool calls with in-process fixture market data."""

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import anyio
import exchange_calendars as xcals
import pytest
from mcp import ClientSession
from mcp.server.mcpserver import MCPServer
from mcp.shared.memory import create_client_server_memory_streams
from test_study_workflow import CountingHistory

from alphamosaic.core.agent_evidence import MAX_EVIDENCE_BYTES
from alphamosaic.core.service import ApplicationService
from alphamosaic.mcp.server import create_server


@asynccontextmanager
async def connection(server: MCPServer):
    lowlevel = server._lowlevel_server
    async with anyio.create_task_group() as tasks, create_client_server_memory_streams() as (client, peer):
        tasks.start_soon(lowlevel.run, *peer, lowlevel.create_initialization_options())
        async with ClientSession(*client, read_timeout_seconds=20) as session:
            await session.initialize()
            yield session


async def call(client: ClientSession, tool: str, **args: Any) -> dict[str, Any]:
    result = await client.call_tool(tool, args)
    assert not result.is_error and isinstance(result.structured_content, dict), result.content
    return result.structured_content


async def run_study(client: ClientSession, **options: Any) -> dict[str, Any]:
    queued = await call(client, "research_start", **options)
    assert queued["status"] == "QUEUED"
    async with asyncio.timeout(25):
        while True:
            state = await call(client, "research_status", job_id=queued["job_id"])
            assert "result" not in state and len(json.dumps(state)) < 512
            if state["status"] not in {"QUEUED", "RUNNING"}:
                return state
            await asyncio.sleep(0.04)


def check_refs(folder: Path, refs: list[str]) -> None:
    assert refs
    for ref in refs:
        filename, pointer = ref.split("#")
        assert filename in {"report.json", "study.json"}
        value = json.loads((folder / filename).read_bytes())
        for key in pointer.removeprefix("/").split("/"):
            value = value[int(key)] if isinstance(value, list) else value[key]


async def test_restricted_profile_reuses_snapshot_across_tools_and_reconnections(tmp_path):
    history = CountingHistory()
    service = ApplicationService(tmp_path, history)
    server = create_server(service, profile="agent")
    async with connection(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert {
            "research_start", "research_status", "research_evidence", "get_signal_history",
            "get_forward_performance", "evaluate_forward", "cancel_queued_job",
            "research_scenario", "research_note", "research_recall",
        } == tools.keys()
        assert not {"submit_agent_research", "agent_capabilities", "run_study",
                    "job_status", "get_study_report", "run_research_plan"} & tools.keys()
        scenario_annotation = tools["research_scenario"].annotations
        assert scenario_annotation and scenario_annotation.read_only_hint and not scenario_annotation.open_world_hint
        assert tools["research_start"].annotations and tools["research_start"].annotations.open_world_hint
        assert tools["research_evidence"].annotations and tools["research_evidence"].annotations.read_only_hint
        state = await run_study(client, symbols=["aaa", "BBB"], top=1, extended=True, freeze=True,
                                strategy="momentum", fee_bps=9.75, slippage_bps=4.25)
        assert state["status"] == "READY" and state["study_status"] == "COMPLETED"
        assert state["acceptance"] == "FIXTURE"
        run_id = state["run_id"]
        study = service.study_report(run_id)
        assert sorted(history.calls) == ["AAA", "BBB", "QQQM", "SPY"]
        assert study["parameters"]["strategy"] == "momentum"
        assert study["parameters"]["fee_bps"] == 9.75
        assert study["parameters"]["slippage_bps"] == 4.25
        for section in ("overview", "strategy", "portfolio", "sources", "stock"):
            symbol = study["ranking"][0]["ticker"] if section == "stock" else None
            result = await call(client, "research_evidence", run_id=run_id, section=section, symbol=symbol)
            assert result["status"] == "READY"
            assert result["cutoff"] == state["cutoff"]
            assert result["broker_enabled"] is False
            assert len(json.dumps(result, separators=(",", ":")).encode()) <= MAX_EVIDENCE_BYTES
            check_refs(tmp_path / "reports" / run_id, result["evidence_refs"])
            if section == "overview":
                assert result["frozen_signal_ids"] == []
                assert result["ranking"][0]["score"] == study["ranking"][0]["score"]
            elif section == "stock":
                assert result["factors"] == study["ranking"][0]["factors"]
                assert result["citation"] == f"stock:{symbol}"
            elif section == "strategy":
                assert result["walk_forward"]["reason"] == "INSUFFICIENT_OOS_SAMPLE"
                assert result["metrics"] == study["strategy"]["result"]["metrics"]
                assert result["benchmarks"]["SPY"]["return"] == study["strategy"]["result"]["benchmarks"]["SPY"]["return"]
            elif section == "portfolio":
                assert result["portfolio"] == study["portfolio"]
            elif section == "sources":
                assert all(row["data_quality"] == "FIXTURE" for row in result["sources"])
        other = next(t for t in study["universe"] if t != study["ranking"][0]["ticker"])
        detail = await call(client, "research_evidence", run_id=run_id, section="stock", symbol=other)
        assert detail["rank"] is None and detail["signal"] is None and detail["snapshot"]["close"] > 0
        assert detail["factor_origin"] == "RECOMPUTED_FROM_SNAPSHOT_OUTSIDE_TOP"
    async with connection(server) as reopened:
        assert await call(reopened, "research_status", job_id=state["job_id"]) == state
        assert len(history.calls) == 4
        assert (await run_study(reopened, symbols=["AAA"]))["status"] == "READY"
        (tmp_path / "reports" / run_id / "replay.json").write_bytes(b"{}")
        invalid = await call(reopened, "research_evidence", run_id=run_id)
        assert invalid["status"] == "DEGRADED" and "ranking" not in invalid
        assert invalid["diagnostics"] == ["REPORT_VERIFICATION_FAILED"]
        invalid_scenario = await call(reopened, "research_scenario", run_id=run_id, slippage_bps=20)
        assert invalid_scenario["status"] == "DEGRADED" and "scenario" not in invalid_scenario


async def test_agent_preserves_provider_failures_and_rejects_invalid_input(tmp_path):
    history = CountingHistory()
    server = create_server(ApplicationService(tmp_path, history), profile="agent")
    async with connection(server) as client:
        for inputs in ({"symbols": []}, {"symbols": ["../x"]}, {"limit": 11}, {"top": 6},
                       {"strategy": "quality"}, {"slippage_bps": -1}, {"fee_bps": 1001}):
            assert (await call(client, "research_start", **inputs))["status"] == "INVALID_INPUT"
        assert not history.calls
        assert (await call(client, "research_evidence", run_id="../x"))["status"] == "INVALID_INPUT"
        assert (await call(client, "research_evidence", run_id="0"*32))["status"] == "MISSING"
        state = await run_study(client, symbols=["AAA", "BAD"])
        assert state["status"] == state["study_status"] == "DEGRADED"
        run_id = state["run_id"]
        overview = await call(client, "research_evidence", run_id=run_id)
        assert "TIMEOUT" in overview["exclusions"]["BAD"]
        error = await call(client, "research_evidence", run_id=run_id, section="stock", symbol="BAD")
        assert error["status"] == "MISSING" and error["snapshot"] is None
        strategy = await call(client, "research_evidence", run_id=run_id, section="strategy")
        assert strategy["metrics"] is None and strategy["provider_failures"] == {"BAD": "TIMEOUT"}
        blocked = await call(client, "research_scenario", run_id=run_id, fee_bps=10)
        assert blocked["status"] == "DEGRADED" and blocked["delta"] is None
        assert blocked["scenario"]["provider_failures"] == {"BAD": "TIMEOUT"}
        filtered = await call(client, "research_evidence", run_id=run_id, section="sources", symbol="BAD")
        assert [row["status"] for row in filtered["sources"]] == ["TIMEOUT"]
        assert (await call(client, "research_evidence", run_id=run_id, section="stock"))["status"] == "INVALID_INPUT"
        discovered = await run_study(client, limit=3, top=2)
        result = await call(client, "research_evidence", run_id=discovered["run_id"])
        assert result["universe"] == ["AAA", "BBB", "CCC"]
        assert len(result["ranking"]) == 2


def test_invalid_profile_does_not_fall_back_to_full():
    with pytest.raises(ValueError, match="profile"):
        create_server(profile="unknown")  # type: ignore[arg-type]


async def test_read_only_scenario_replays_the_entire_universe_and_preserves_holdout_and_files(tmp_path, monkeypatch):
    provider = CountingHistory()
    sessions = xcals.get_calendar("XNYS").sessions_in_range(
        (provider.now - timedelta(days=400)).date(), provider.sessions[-1],
    )
    provider.sessions = [s.date() for s in sessions[-255:]]
    app = ApplicationService(tmp_path, provider)
    study = app.study(["AAA", "BBB"], top=1, strategy="equal_weight")
    run_id = study["run_id"]

    def hashes():
        return {p.relative_to(tmp_path): hashlib.sha256(p.read_bytes()).digest()
                for p in tmp_path.rglob("*") if p.is_file()}

    initial = hashes()
    async with connection(create_server(app, profile="agent")) as client:
        for args in ({"strategy": "quality"}, {"strategy": "bogus"}, {"slippage_bps": -1.0},
                     {"fee_bps": 1001.0}):
            assert (await call(client, "research_scenario", run_id=run_id, **args))["status"] == "INVALID_INPUT"
        assert (await call(client, "research_scenario", run_id="../bad"))["status"] == "INVALID_INPUT"
        assert (await call(client, "research_scenario", run_id="a" * 32))["status"] == "MISSING"
        scenario = await call(client, "research_scenario", run_id=run_id, slippage_bps=20, fee_bps=0)
        assert scenario["status"] == "READY" and scenario["universe"] == ["AAA", "BBB"]
        assert scenario["cutoff"] == study["cutoff"] and not scenario["baseline_recomputed"]
        assert scenario["acceptance"] == "FIXTURE" and scenario["broker_enabled"] is False
        before, after = scenario["baseline"], scenario["scenario"]
        assert before["net_return_after_costs"] == study["strategy"]["result"]["net_return_after_costs"]
        assert after["parameters"] == {"fee_bps": 0, "slippage_bps": 20, "strategy": "equal_weight"}
        assert before["walk_forward"]["fold_count"] == after["walk_forward"]["fold_count"] == 2
        assert after["total_execution_cost_usd"] != before["total_execution_cost_usd"]
        windows = study["strategy"]["result"]["walk_forward"]["folds"]
        for key in ("fills", "total_execution_cost_usd"):
            assert before["walk_forward"][key] == sum(row[key] for row in windows)
        assert before["evaluation_status"] == study["strategy"]["status"]
        assert before["diagnostics"] == study["strategy"]["diagnostics"][:6]
        assert not scenario["paired_folds_truncated"]
        for pair, fold in zip(scenario["paired_fold_returns"], windows, strict=True):
            assert pair["baseline"] == fold["metrics"]["return"]
            assert pair["benchmarks"] == {s: data["return"] for s, data in fold["benchmarks"].items()}
        delta = scenario["delta"]
        assert delta["total_execution_cost_usd"] == after["total_execution_cost_usd"] - before["total_execution_cost_usd"]
        assert delta["pooled_metrics"]["return"] == (
            after["walk_forward"]["pooled_metrics"]["return"] - before["walk_forward"]["pooled_metrics"]["return"]
        )
        assert len(json.dumps(scenario, separators=(",", ":")).encode()) <= MAX_EVIDENCE_BYTES
        monkeypatch.setattr("alphamosaic.core.service.__version__", "changed-for-test")
        revised = await call(client, "research_scenario", run_id=run_id, strategy="momentum")
        assert revised["baseline_recomputed"] and revised["scenario"]["parameters"]["strategy"] == "momentum"
        assert revised["versions"] == {"study": study["version"], "runtime": "changed-for-test"}
        assert revised["recorded_baseline"]["metrics"] == study["strategy"]["result"]["metrics"]
    assert hashes() == initial and len(provider.calls) == 4
