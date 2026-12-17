"""Explicit live exercise of the installed CLI, stdio and authenticated HTTP server."""

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import PaginatedRequestParams

from alphamosaic import __version__


async def call(session: ClientSession, tool: str, **args: Any) -> dict[str, Any]:
    response = await session.call_tool(tool, args)
    if response.is_error or not isinstance(response.structured_content, dict):
        raise RuntimeError(f"{tool} did not return structured content: {str(response.content)[:500]}")
    return response.structured_content


async def exercise(session: ClientSession, run_id: str, *, submit: bool) -> dict[str, Any]:
    protocol = (await session.initialize()).protocol_version
    names: list[str] = []
    cursor = None
    while True:
        page = await session.list_tools(params=PaginatedRequestParams(cursor=cursor) if cursor else None)
        names.extend(t.name for t in page.tools)
        cursor = page.next_cursor
        if not cursor:
            break
    assert len(names) == len(set(names)) == 39
    status = await call(session, "system_status")
    assert status["version"] == __version__ and not status["broker_enabled"]
    bad = await call(session, "compare_stocks", symbols=["AAPL", "aapl"])
    assert bad["status"] == "INVALID_INPUT"
    snapshot = await call(session, "analyze_stock", symbol="MSFT")
    assert snapshot["status"] == "READY" and snapshot["snapshot"]["data_quality"] == "HISTORICAL"
    report = await call(session, "get_study_report", run_id=run_id)
    assert report["run_id"] == run_id and report["strategy"]["result"]["observations"] >= 65
    rank = await call(session, "rank_opportunities", run_id=run_id)
    assert [r["ticker"] for r in rank["candidates"]] == [r["ticker"] for r in report["ranking"]]
    result = {"protocol": protocol, "tool_count": len(names), "read_run_id": run_id,
              "snapshot_session": snapshot["snapshot"]["session"], "input_recovery": True}
    if submit:
        task = await call(session, "run_study", symbols=["AAPL", "MSFT", "JPM"], top=2)
        assert task["status"] == "QUEUED"
        job: dict[str, Any] = {}
        for _ in range(120):
            job = await call(session, "job_status", job_id=task["job_id"])
            if job["status"] not in {"QUEUED", "RUNNING"}:
                break
            await asyncio.sleep(1)
        assert job["status"] == "READY", (job["status"], job.get("diagnostics"))
        saved = await call(session, "get_study_report", run_id=job["result"]["run_id"])
        assert saved == job["result"] and len(saved["research"]) == 2
        result.update(job_id=task["job_id"], job_run_id=saved["run_id"])
    return result


async def protocols(home: Path, run_id: str, source: str = "market_history_extended") -> dict[str, Any]:
    args = ["-m", "alphamosaic.cli.app", "mcp", "serve"]
    config = {"ALPHAMOSAIC_HOME": str(home), "ALPHAMOSAIC_SOURCE": source}
    params = StdioServerParameters(command=sys.executable, args=args, env=config)
    async with stdio_client(params) as streams, ClientSession(*streams, read_timeout_seconds=60) as session:
        stdio = await exercise(session, run_id, submit=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    bearer = secrets.token_urlsafe(32)
    server = subprocess.Popen(
        [sys.executable, *args, "--http", "--port", str(port)],
        env={**os.environ, **config, "ALPHAMOSAIC_MCP_TOKEN": bearer},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
    )
    try:
        async with httpx2.AsyncClient(timeout=10, trust_env=False) as client:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError("HTTP MCP exited before startup")
                try:
                    if (await client.get(url + "/health")).status_code == 200:
                        break
                except httpx2.ConnectError:
                    pass
                await asyncio.sleep(0.25)
            else:
                raise TimeoutError("HTTP health deadline")
            assert (await client.post(url + "/mcp")).status_code == 401
            client.headers["Authorization"] = "Bearer " + bearer
            async with streamable_http_client(url + "/mcp", http_client=client) as streams:
                async with ClientSession(*streams, read_timeout_seconds=60) as session:
                    http = await exercise(session, run_id, submit=False)
                    job = await call(session, "job_status", job_id=stdio["job_id"])
                    assert job["result"]["run_id"] == stdio["job_run_id"]
                    http.update(unauthorized=401, persisted_job_read=True)
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=10)
    return {"stdio": stdio, "http": http, "http_stopped": server.poll() is not None}


def main(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=False)
    cli = Path(sys.executable).with_name("alphamosaic.exe" if os.name == "nt" else "alphamosaic")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ALPHAMOSAIC_") and k != "PYTHONPATH"}
    env.update(ALPHAMOSAIC_HOME=str(home), PYTHONUTF8="1")

    def invoke(*args: str, source: str = "market_history_extended") -> dict[str, Any]:
        process = subprocess.run([str(cli), *args], env={**env, "ALPHAMOSAIC_SOURCE": source},
                                 timeout=280, capture_output=True, encoding="utf-8")
        if process.returncode:
            raise RuntimeError(f"{args} exited {process.returncode}: {process.stderr[-1400:]} {process.stdout[:800]}")
        return json.loads(process.stdout)

    doctor = invoke("doctor")
    assert doctor["version"] == __version__ and doctor["broker_enabled"] is False
    rounds = []
    run: dict[str, Any] = {}
    for _ in range(2):
        started = time.monotonic()
        run = invoke("study", "AAPL,MSFT,JPM", "--extended", "--top", "3", *(["--freeze"] if not rounds else []), source="market_history")
        duration = time.monotonic() - started
        folder = home / "reports" / run["run_id"]
        check = invoke("study-report", run["run_id"])
        assert check["acceptance"] == "REAL_DATA" and check["status"] == "COMPLETED"
        assert len(check["ranking"]) == len(check["research"]) == 3
        assert check["portfolio"]["status"] == "COMPUTED"
        assert all(x["fused_signal"]["sources"] for x in check["research"])
        evaluation = check["strategy"]["result"]
        assert evaluation["total_execution_cost_usd"] > 0 and set(evaluation["benchmarks"]) == {"SPY", "QQQM"}
        assert evaluation["walk_forward"]["observations"] >= 63
        scan = json.loads((folder / "report.json").read_bytes())["report"]
        assert scan["run_id"] == run["run_id"]
        sources = scan["source_batches"]
        assert all(row["bars"][-1]["data_quality"] == "HISTORICAL" for row in sources.values())
        hits = sum(row["evidence"][0]["provenance"].get("cache") == "HIT" for row in sources.values())
        if rounds:
            assert hits == len(sources) and run["metrics"] == rounds[0]["metrics"]
        rounds.append({"run_id": run["run_id"], "seconds": round(duration, 2), "cache_hits": hits,
                       "cutoff": run["cutoff"], "scan": run["scan_status"], "sessions": run["observations"],
                       "folds": run["folds"], "metrics": run["metrics"], "hashes": json.loads((folder / "sha256.json").read_bytes())})
        for name, digest in rounds[-1]["hashes"].items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
    assert rounds[0]["run_id"] != rounds[1]["run_id"]
    frozen = invoke("forward-status")["signals"]
    assert frozen and all(s["entry_conditions"]["run_id"] == rounds[0]["run_id"] for s in frozen)
    signal = invoke("forward-evaluate", frozen[0]["signal_id"])
    assert signal["status"] in {"PENDING", "DEGRADED"} and not signal["broker_enabled"]
    scan = invoke("scan", "--universe-limit", "5", "--top", "3")
    assert scan["eligible_count"] and scan["acceptance"] == "REAL_DATA"
    compared = invoke("compare", "MSFT,JPM")
    assert len(compared["symbols"]) == 2
    assert invoke("portfolio", "AAPL,MSFT")["status"] == "READY"
    assert invoke("opportunities", "--symbols", "AAPL,MSFT,JPM")["preliminary_count"] > 0
    backup = invoke("analyze", "AAPL", source="market_history")
    assert backup["snapshot"]["source"] == "Market History"
    quick = invoke("study", "AAPL,MSFT,JPM", source="market_history")
    assert quick["observations"] == 100 and quick["walk_forward_status"] == "BLOCKED"
    mcp = asyncio.run(asyncio.wait_for(protocols(home, run["run_id"]), timeout=200))
    summary = {"version": __version__, "python": sys.version.split()[0], "rounds": rounds, **mcp,
               "discovery": {"requested": scan["universe_count"], "eligible": scan["eligible_count"]},
               "short_history_source": backup["snapshot"]["source"], "quick_sessions": quick["observations"], "quick_run_id": quick["run_id"], "forward": signal["status"],
               "broker_enabled": False, "remote_chatgpt": "NOT_VERIFIED"}
    (home / "acceptance.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Live acceptance requires Python assertions enabled")
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", required=True, action="store_true")
    parser.add_argument("--home", required=True, type=Path)
    main(parser.parse_args().home.resolve())
