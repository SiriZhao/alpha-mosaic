"""Start the generated project transport, with optional public-market research and reconnection."""

import argparse
import asyncio
import hashlib
import json
import os
import time
import tomllib
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TOOLS = {
    "research_start", "research_status", "research_evidence", "research_scenario", "research_note",
    "research_recall", "get_signal_history", "get_forward_performance", "evaluate_forward",
    "cancel_queued_job",
}


def server_parameters(project: Path, server: dict[str, Any]) -> StdioServerParameters:
    # The SDK's default environment drops UV_OFFLINE. Never pass the entire parent environment.
    env = None
    if "UV_OFFLINE" in os.environ:
        keys = ("UV_OFFLINE", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_DOWNLOADS", "UV_LINK_MODE")
        env = {key: os.environ[key] for key in keys if key in os.environ}
    return StdioServerParameters(command=server["command"], args=server["args"], cwd=str(project), env=env)


async def call(client: ClientSession, tool: str, **arguments: Any) -> dict[str, Any]:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error and isinstance(result.structured_content, dict), tool
    return result.structured_content


async def check_peers(project: Path, config: dict, run_id: str | None = None) -> dict:
    servers = config["mcp_servers"]
    counts = {}
    all_names = set(TOOLS)
    for profile, expected in (("evidence", 4), ("lab", 14)):
        server = servers[f"alphamosaic-{profile}"]
        base = servers["alphamosaic"]
        assert server["args"] == [*base["args"], "--profile", profile]
        assert server["command"] == base["command"]
        params = server_parameters(project, server)
        async with stdio_client(params) as streams, ClientSession(*streams, read_timeout_seconds=90) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            names = {t.name for t in tools}
            assert len(names) == len(tools) == expected and not names & all_names
            all_names |= names
            counts[profile] = len(tools)
            if profile == "evidence":
                receipt = await call(client, "verify_study", run_id=run_id or "0" * 32)
                assert receipt["status"] == ("READY" if run_id else "MISSING")
                if run_id:
                    assert receipt["run_id"] == run_id and receipt["acceptance"] == "REAL_DATA"
                assert (await call(client, "forward_calendar"))["automatic_unlock"] is False
            else:
                assert (await call(client, "research_strategies"))["strategies"]
                assert (await call(client, "research_plans"))["broker_enabled"] is False
    assert len(all_names) == 28
    return counts


async def verify(project: Path, live: bool, extended: bool, compact: bool = False) -> dict[str, Any]:
    config = tomllib.loads((project / ".codex/config.toml").read_text("utf-8-sig"))
    if compact:
        assert not {"alphamosaic-lab", "alphamosaic-evidence"} & config["mcp_servers"].keys()
    server = config["mcp_servers"]["alphamosaic"]
    assert server["args"][-3:-1] == ["alphamosaic.mcp.agent", "--home"]
    params = server_parameters(project, server)
    before = time.monotonic()
    output: dict[str, Any] = {"model_turns": "NOT_RUN", "live": live, "extended": extended}
    async with stdio_client(params) as streams, ClientSession(*streams, read_timeout_seconds=90) as client:
        init = await client.initialize()
        catalog = await client.list_tools()
        assert {t.name for t in catalog.tools} == TOOLS
        output.update(protocol=init.protocol_version, tools=len(catalog.tools),
                      ready_s=round(time.monotonic() - before, 3))
        invalid = await call(client, "research_start", symbols=["../oops"])
        assert invalid["status"] == "INVALID_INPUT"
        history = await call(client, "research_recall")
        assert history["status"] == "READY"
        if not live:
            if not compact:
                output["peer_servers"] = await check_peers(project, config)
            return output
        start = await call(client, "research_start", symbols=["AAPL", "MSFT", "JPM"], extended=extended)
        async with asyncio.timeout(600):
            while True:
                state = await call(client, "research_status", job_id=start["job_id"])
                if state["status"] not in {"RUNNING", "QUEUED"}:
                    break
                await asyncio.sleep(2)
        assert state["acceptance"] == "REAL_DATA" and state["status"] == "READY", state
        run = state["run_id"]
        output.update(run_id=run, cutoff=state["cutoff"], acceptance=state["acceptance"],
                      study_s=round(time.monotonic() - before, 3))
        views = {}
        for key in ("overview", "stock", "strategy", "portfolio", "sources"):
            view = await call(client, "research_evidence", run_id=run, section=key,
                              symbol="MSFT" if key == "stock" else None)
            assert view["status"] == "READY" and view["evidence_refs"] and view["run_id"] == run
            views[key] = view
        output.update(scan=views["overview"]["scan_status"],
                      sources={s["symbol"]: [s["source"], s["row_count"], s["data_quality"]]
                               for s in views["sources"]["sources"]},
                      bytes_by_section={k: len(json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode())
                                        for k, v in views.items()})
        assert set(output["sources"]) >= {"AAPL", "MSFT", "JPM", "SPY", "QQQM"}
        folder = Path(server["args"][-1]) / "reports" / run
        original = (folder / "sha256.json").read_bytes()
        output["study_json_bytes"] = (folder / "study.json").stat().st_size
    async with stdio_client(params) as streams, ClientSession(*streams, read_timeout_seconds=90) as client:
        await client.initialize()
        assert await call(client, "research_status", job_id=start["job_id"]) == state
        assert run in {s["run_id"] for s in (await call(client, "research_recall"))["studies"]}
        case = await call(client, "research_scenario", run_id=run, slippage_bps=10)
        assert case["status"] == "READY" and case["acceptance"] == "REAL_DATA", case.get("diagnostics")
        assert case["baseline"]["parameters"]["slippage_bps"] == 5
        assert case["scenario"]["parameters"]["slippage_bps"] == 10
        assert case["baseline"]["metrics"]["return"] == views["strategy"]["metrics"]["return"]
        assert (folder / "sha256.json").read_bytes() == original
        for name, expected in json.loads(original).items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == expected
        output.update(unchanged=True, reconnect=True, net_return=case["baseline"]["metrics"]["return"],
                      scenario_net_return=case["scenario"]["metrics"]["return"],
                      delta=case["delta"]["metrics"]["return"],
                      folds=case["baseline"]["walk_forward"]["fold_count"])
        if extended:
            assert output["folds"] >= 1
            windows = views["strategy"]["walk_forward"]["folds"]
            assert not case["paired_folds_truncated"]
            for pair, window in zip(case["paired_fold_returns"], windows, strict=True):
                assert pair["benchmarks"] == window["benchmark_returns"]
                assert pair["start"] == window["test_start"] and pair["end"] == window["test_end"]
            assert case["baseline"]["evaluation_status"] == views["strategy"]["evaluation_status"]
            assert case["baseline"]["diagnostics"] == views["strategy"]["diagnostics"]
            output["scenario_bytes"] = len(json.dumps(case, separators=(",", ":")).encode())
            output["paired_folds_verified"] = len(windows)
            output["oos_delta"] = case["delta"]["pooled_metrics"]["return"]
            output["evaluation_status"] = case["baseline"]["evaluation_status"]
    if not compact:
        output["peer_servers"] = await check_peers(project, config, run)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True, help="Trusted workspace connected by install.py")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--compact", action="store_true")
    options = parser.parse_args()
    if options.extended and not options.live:
        parser.error("--extended requires --live")
    print(json.dumps(asyncio.run(verify(options.project.resolve(), options.live, options.extended, options.compact)), indent=2))
