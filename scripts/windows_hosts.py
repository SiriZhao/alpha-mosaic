"""Explicit local acceptance of a trusted Windows package, with no model turns.

Run with python -m scripts.windows_hosts. Every invocation creates a private project.
Use --live only to request an additional public-history study through Codex.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import PaginatedRequestParams

from scripts import agent_smoke
from scripts import verify_agent_hosts as native

Record = dict[str, Any]
FILES = {"report.json", "study.json", "replay.json", "report.md", "study.md"}


def require(valid: bool, reason: str) -> None:
    if not valid:
        raise native.ProbeFailure(reason)


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def job_receipt(state: Record) -> Record:
    """Retain job lifecycle fields only, without provider errors or transport metadata."""
    keys = ("job_id", "status", "run_id", "study_status", "acceptance", "cutoff", "polls")
    return {key: state[key] for key in keys if key in state}


def checked_report(path: Path) -> str:
    require(bool(re.fullmatch("[a-f0-9]{32}", path.name)), "Invalid study id")
    manifest = path / "sha256.json"
    require(not manifest.is_symlink(), "Unsafe report manifest")
    data = manifest.read_bytes()
    entries = json.loads(data)
    require(set(entries) == FILES, "Expected an immutable study with a replay ledger")
    for name in FILES:
        item = path / name
        require(not item.is_symlink() and fingerprint(item) == entries[name], "Study hash mismatch")
    study = json.loads((path / "study.json").read_bytes())
    require(study["run_id"] == path.name and study["status"] == "COMPLETED"
            and study["acceptance"] == "REAL_DATA" and not study["freeze_requested"]
            and not study["frozen_signal_ids"], "Expected completed, unfrozen historical study")
    return hashlib.sha256(data).hexdigest()


def import_report(source: Path, home: Path, expected: str) -> Path:
    """Copy only approved files to a new study directory in the private lab."""
    require(checked_report(source) == expected, "Snapshot not pinned")
    destination = home / "reports" / source.name
    require(destination.resolve() == destination, "Unexpected report destination")
    destination.mkdir(parents=True, exist_ok=False)
    for name in FILES | {"sha256.json"}:
        shutil.copyfile(source / name, destination / name)
    require(checked_report(destination) == expected, "Copied study failed verification")
    return destination


async def inventory(client: ClientSession, compact: bool, version: str) -> Record:
    protocol = (await client.initialize()).protocol_version
    names: list[str] = []
    cursor = None
    while True:
        page = await client.list_tools(
            params=PaginatedRequestParams(cursor=cursor) if cursor else None,
        )
        names.extend(t.name for t in page.tools)
        require(all(t.description for t in page.tools), "Missing tool description")
        cursor = page.next_cursor
        if not cursor:
            break
    require(len(names) == len(set(names)) == (10 if compact else 39), "Tool count changed")
    if compact:
        require(set(names) == agent_smoke.TOOLS, "Unexpected compact catalog")
        status = await agent_smoke.call(client, "get_forward_performance")
        require(status["signal_count"] == 0, "Unexpected paper signal")
    else:
        status = await agent_smoke.call(client, "get_system_status")
        require(status["version"] == version, "Unexpected full server version")
    require(status["broker_enabled"] is False, "Missing safety boundary")
    return {"protocol": protocol, "count": len(names), "tools": sorted(names),
            "broker_enabled": False, "status": "PASS"}


async def http_probe(python: Path, project: Path, env: dict[str, str], compact: bool,
                     version: str) -> Record:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    endpoint = f"http://127.0.0.1:{port}"
    bearer = secrets.token_urlsafe(32)
    cmd = [str(python), "-I", "-m", "alphamosaic.cli.app", "mcp", "serve", "--http",
           "--port", str(port), *(["--agent"] if compact else [])]
    with native.launch(cmd, project, {**env, "ALPHAMOSAIC_MCP_TOKEN": bearer}) as process:
        async with httpx2.AsyncClient(timeout=10, trust_env=False) as client:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                require(process.poll() is None, "HTTP child exited before startup")
                try:
                    health = await client.get(endpoint + "/health")
                    if health.status_code == 200 and health.json().get("authentication_required"):
                        break
                except httpx2.ConnectError:
                    pass
                await asyncio.sleep(0.3)
            else:
                raise native.ProbeFailure("HTTP health timeout")
            path = endpoint + "/mcp"
            missing = await client.post(path)
            wrong = await client.post(path, headers={"Authorization": "Bearer invalid"})
            require(missing.status_code == wrong.status_code == 401, "HTTP auth check failed")
            client.headers["Authorization"] = "Bearer " + bearer
            async with streamable_http_client(path, http_client=client) as streams:
                async with ClientSession(*streams, read_timeout_seconds=90) as session:
                    summary = await inventory(session, compact, version)
    # Windows can release the venv launcher a moment before its interpreter
    # closes the listener. Check actual port closure, not only the parent PID.
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        with socket.socket() as check:
            check.settimeout(1)
            if check.connect_ex(("127.0.0.1", port)) != 0:
                break
        await asyncio.sleep(0.25)
    else:
        raise native.ProbeFailure("HTTP server did not stop")
    return {**summary, "missing_bearer": 401, "invalid_bearer": 401, "stopped": True}


async def offline_queue(server: Record, project: Path, env: dict[str, str], version: str) -> Record:
    # The local socket has no forwarder. It holds two HTTP CONNECT attempts while
    # we cancel a third task, then closes. No market response or fixture is supplied.
    with socket.socket() as hold:
        hold.bind(("127.0.0.1", 0))
        hold.listen(16)
        proxy = f"http://127.0.0.1:{hold.getsockname()[1]}"
        local = {**env, "HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "ALL_PROXY": proxy,
                 "NO_PROXY": "localhost,127.0.0.1", "ALPHAMOSAIC_TIMEOUT": "5"}
        params = StdioServerParameters(
            command=server["command"], args=server["args"], cwd=str(project), env=local,
        )
        async with stdio_client(params) as streams, ClientSession(
            *streams, read_timeout_seconds=90,
        ) as client:
            summary = await inventory(client, True, version)

            async def start(ticker: str) -> str:
                request = await agent_smoke.call(client, "research_start", symbols=[ticker],
                                                 freeze=False)
                require(request["status"] == "QUEUED", "Study submission failed")
                return request["job_id"]

            first = await start("AAPL")
            require(first == await start("AAPL"), "In-flight requests were not deduplicated")
            second = await start("MSFT")
            queued = await start("JPM")
            cancel = await agent_smoke.call(client, "cancel_queued_job", job_id=queued)
            require(cancel["status"] == "CANCELLED", "Queued cancellation failed")
            hold.setblocking(False)
            conn, _ = await asyncio.wait_for(asyncio.get_running_loop().sock_accept(hold), 10)
            conn.close()
            hold.close()
            states = []
            async with asyncio.timeout(60):
                for job in [first, second, queued]:
                    while True:
                        state = await agent_smoke.call(client, "research_status", job_id=job)
                        if state["status"] not in {"QUEUED", "RUNNING"}:
                            break
                        await asyncio.sleep(0.2)
                    states.append(state)
            require(states[-1]["status"] == "CANCELLED"
                    and all(s["status"] in {"DEGRADED", "FAILED"} and
                            s.get("acceptance") not in {"REAL_DATA", "FIXTURE"} for s in states[:2]),
                    "Outage must stay visible")
            return {**summary, "local_outage_injection": [job_receipt(s) for s in states[:2]],
                    "cancelled": queued, "deduplicated": True}


def submit(channel: native.ControlChannel, thread: str) -> Record:
    started = native.call(channel, thread, "research_start", symbols=["AAPL", "MSFT", "JPM"],
                          extended=True, freeze=False)
    require(started["status"] == "QUEUED", "Codex did not receive a queue receipt")
    for attempt in range(300):
        state = native.call(channel, thread, "research_status", job_id=started["job_id"])
        if state["status"] not in {"QUEUED", "RUNNING"}:
            return {**state, "polls": attempt + 1}
        time.sleep(2)
    raise native.ProbeFailure("Codex study did not finish")


def historical_sources(report: Record) -> Record:
    """Record provenance, timing and coverage without copying supplier observations."""
    batches = report["source_batches"]
    require(set(batches) == {"AAPL", "MSFT", "JPM", "SPY", "QQQM"}, "Unexpected study coverage")
    cutoff = datetime.fromisoformat(report["cutoff"])
    require(cutoff.utcoffset() is not None, "Naive study cutoff")
    result: Record = {}
    for ticker, batch in batches.items():
        bars = batch["bars"]
        sessions = [b["session"] for b in bars]
        require(batch["status"] == "OK" and len(sessions) >= 189
                and sessions == sorted(set(sessions)), "Missing or unordered study sessions")
        source, = [row for row in batch["evidence"] if row["endpoint"] == "history"]
        require(source["status"] == "OK" and source["row_count"] == len(bars)
                and source["symbol"] == ticker and source["data_quality"] == "HISTORICAL"
                and source["pit_status"] == "RECONSTRUCTED" and source["adjustment_policy"] == "RAW"
                and datetime.fromisoformat(source["known_at"]) <= cutoff,
                "Unverified historical provenance")
        for bar in bars:
            require(all(bar[key] == source[key] for key in (
                "symbol", "source", "pit_status", "currency", "data_quality", "adjustment_policy",
            )) and datetime.fromisoformat(bar["known_at"]) <= cutoff, "Study bar provenance mismatch")
        result[ticker] = {k: source[k] for k in (
            "source", "row_count", "requested_at", "completed_at", "data_quality",
            "pit_status", "adjustment_policy", "currency",
        )}
        result[ticker].update(first_session=sessions[0], last_session=sessions[-1],
                              missing_leading=source["provenance"].get("missing_leading_sessions"),
                              cache=source["provenance"].get("cache"))
    return result


def cross_check(channel: native.ControlChannel, thread: str, run: str, saved: Record) -> Record:
    """Read the same verified study through two separately configured MCP servers."""
    study = saved["study.json"]
    params, replay = study["parameters"], study["strategy"]["result"]
    inputs = json.dumps(
        saved["report.json"]["report"]["source_batches"],
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    metrics = replay["metrics"]
    response = native.call(channel, thread, "verify_study", server=native.EVIDENCE, run_id=run)
    require(response["status"] == "READY" and response["run_id"] == run
            and response["kind"] == "MARKET" and response["study_status"] == study["status"]
            and response["code"] == study["version"] and response["universe"] == study["universe"]
            and response["alpha_status"] == "NO_DEMONSTRATED_ALPHA"
            and response["input_digest"] == hashlib.sha256(inputs).hexdigest()
            and response["costs"] == {k: params[k] for k in ("fee_bps", "slippage_bps")}
            and response["observations"] == replay["observations"]
            and response["strategy"] == params["strategy"]
            and response["metrics"] == {"total_return": metrics["return"], "cagr": metrics["cagr"],
                                        "max_drawdown": metrics["max_drawdown"]}
            and response["acceptance"] == study["acceptance"]
            and datetime.fromisoformat(response["cutoff"]) == datetime.fromisoformat(study["cutoff"])
            and response["broker_enabled"] is False and response["evidence_refs"],
            "The evidence server did not verify the original study")
    refs = response["evidence_refs"]
    require(set(refs) >= {"sha256.json", "replay.json"} and all(
        ref in {"sha256.json", "replay.json"} or "#" in ref for ref in refs
    ), "Missing manifest or ledger reference")
    native.verify_refs(saved, [ref for ref in refs if "#" in ref])
    return response


def verify_study(channel: native.ControlChannel, thread: str, home: Path, python: Path,
                 env: dict[str, str], run: str, legacy: bool) -> Record:
    path = home / "reports" / run
    manifest = checked_report(path)
    saved = {name: json.loads((path / name).read_bytes()) for name in ("study.json", "report.json")}
    source_cutoff = datetime.fromisoformat(saved["report.json"]["report"]["cutoff"])
    require(source_cutoff == datetime.fromisoformat(saved["study.json"]["cutoff"]),
            "Source and study cutoffs differ")
    sources = historical_sources(saved["report.json"]["report"])
    sections = {}
    for key in ("overview", "strategy", "portfolio", "sources", "stock:AAPL", "stock:MSFT", "stock:JPM"):
        section, _, ticker = key.partition(":")
        data = native.call(channel, thread, "research_evidence", run_id=run,
                           section=section, **({"symbol": ticker} if ticker else {}))
        require(data.get("run_id") == run and data["status"] == "READY"
                and data["cutoff"] == saved["study.json"]["cutoff"]
                and data["broker_enabled"] is False, "Codex evidence mismatch")
        native.verify_refs(saved, data["evidence_refs"])
        sections[key] = data["evidence_refs"]
    verification = None if legacy else cross_check(channel, thread, run, saved)
    if verification:
        raw = native.run([str(python), "-I", "-m", "alphamosaic.cli.app", "verify-study", run],
                         home, env, 150)
        require(verification == json.loads(raw), "CLI and evidence server did not verify the same run")
    comparisons = {}
    for slip in (10, 20):
        case = native.call(channel, thread, "research_scenario", run_id=run,
                           fee_bps=10, slippage_bps=slip)
        raw = native.run([str(python), "-I", "-m", "alphamosaic.cli.app", "study-scenario",
                          run, "--fee-bps", "10", "--slippage-bps", str(slip)], home, env, 150)
        require(case == json.loads(raw), "CLI and Codex scenario mismatch")
        require(case["run_id"] == run and case["cutoff"] == saved["study.json"]["cutoff"]
                and case["broker_enabled"] is False and native.compact_size(case) <= 8192,
                "Scenario does not match the original study")
        native.verify_refs(saved, case["evidence_refs"])
        require(case["status"] == "READY"
                and case["baseline"]["parameters"]["slippage_bps"] == 5
                and case["scenario"]["parameters"]["slippage_bps"] == slip,
                "Incorrect or blocked cost scenario")
        require(not case["paired_folds_truncated"] and bool(case["paired_fold_returns"])
                and len(case["paired_fold_returns"]) == case["baseline"]["walk_forward"]["fold_count"],
                "Missing or truncated paired windows")
        comparisons[str(10 + slip)] = {
            "sha256": hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest(),
            "compact_utf8_bytes": native.compact_size(case),
            "baseline": case["baseline"]["net_return_after_costs"],
            "scenario": case["scenario"]["net_return_after_costs"],
            "delta": case["delta"], "paired_folds": case["paired_fold_returns"],
        }
    note = native.call(channel, thread, "research_note", run_id=run,
                       thesis="Temporary protocol verification only.",
                       countercase="Historical evidence may not generalize.",
                       invalidation="Do not interpret a note as an observation.",
                       citations=["strategy"])
    history = native.call(channel, thread, "research_recall", run_id=run)
    require(note["status"] == "SAVED" and note["kind"] == "MODEL_INFERENCE"
            and history["notes"][0]["note_id"] == note["note_id"], "Temporary note recall failed")
    require(checked_report(path) == manifest, "Scenario or note changed the source report")
    return {"status": "PASS", "run_id": run, "manifest_sha256": manifest,
            "cutoff": saved["study.json"]["cutoff"], "evidence": sections, "sources": sources,
            "cli_equal": True, "one_way_bp": comparisons, "evidence_server": verification,
            "note": note["kind"], "unchanged": True, "freeze": False}


@contextmanager
def control(project: Path, env: dict[str, str]) -> Iterator[tuple[native.ControlChannel, str]]:
    binary = shutil.which("codex")
    if binary is None:
        raise native.ProbeFailure("Codex CLI unavailable")
    with native.launch([binary, "app-server", "--stdio"], project, env) as proc:
        channel = native.ControlChannel(proc, "codex")
        channel.deadline = time.monotonic() + 900
        info = channel.request("initialize", clientInfo={"name": "release_probe", "version": "1"},
                               capabilities={"experimentalApi": True})
        require(Path(info["codexHome"]).resolve() == project.parent / "home/.codex",
                "Codex did not honor isolated profile")
        thread = channel.request("thread/start", cwd=str(project), ephemeral=True,
                                 sandbox="read-only")["thread"]["id"]
        seen = channel.request("mcpServerStatus/list", serverName="alphamosaic", threadId=thread)
        tools = {n for row in seen["data"] if row["name"] == "alphamosaic" for n in row["tools"]}
        require(tools == agent_smoke.TOOLS, "Unexpected Codex tool names")
        yield channel, thread
    require(proc.returncode == 0, "Codex control channel did not close cleanly")


def codex_queue(project: Path, env: dict[str, str]) -> Record:
    """Inject a local black hole in this lab's MCP process only. Never forward traffic."""
    config = project / ".codex/config.toml"
    original = config.read_bytes()
    with socket.socket() as hold:
        hold.bind(("127.0.0.1", 0))
        hold.listen(16)
        hold.settimeout(10)
        proxy = f"http://127.0.0.1:{hold.getsockname()[1]}"
        blocked = {"HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "ALL_PROXY": proxy,
                   "NO_PROXY": "localhost,127.0.0.1", "ALPHAMOSAIC_TIMEOUT": "15"}
        suffix = "\n[mcp_servers.alphamosaic.env]\n" + "".join(
            f"{key} = {json.dumps(value)}\n" for key, value in blocked.items()
        )
        applied = original + suffix.encode()
        config.write_bytes(applied)
        try:
            with control(project, {**env, "NO_PROXY": blocked["NO_PROXY"]}) as (channel, thread):
                def start(ticker: str) -> str:
                    item = native.call(channel, thread, "research_start", symbols=[ticker],
                                       freeze=False)
                    require(item["status"] == "QUEUED", "Unexpected Codex submission state")
                    return item["job_id"]

                def poll(job: str) -> Record:
                    return native.call(channel, thread, "research_status", job_id=job)

                first = start("MSFT")
                require(first == start("MSFT"), "Codex duplicate was not coalesced")
                second = start("AAPL")
                queued = start("JPM")
                require(poll(queued)["status"] == "QUEUED" and poll(first)["status"] == "RUNNING",
                        "Codex could not observe both active and queued jobs")
                cancelled = native.call(channel, thread, "cancel_queued_job", job_id=queued)
                require(cancelled["status"] == "CANCELLED", "Codex queue cancellation failed")
                # Keep the first CONNECT pending until the application sees cancellation.
                conn, _ = hold.accept()
                with conn:
                    stop = native.call(channel, thread, "cancel_queued_job", job_id=first)
                    require(stop["status"] == "CANCEL_REQUESTED", "Active cancellation failed")
                    hold.close()
                deadline = time.monotonic() + 75
                states = []
                for job in (queued, first, second):
                    state = poll(job)
                    while state["status"] in {"RUNNING", "QUEUED"} and time.monotonic() < deadline:
                        time.sleep(0.25)
                        state = poll(job)
                    states.append(state)
                require(states[0]["status"] == states[1]["status"] == "CANCELLED"
                        and states[2]["status"] in {"FAILED", "DEGRADED"}
                        and states[2].get("acceptance") not in {"REAL_DATA", "FIXTURE"},
                        "Codex did not preserve cancellation or outage semantics")
                return {"queued": queued, "running": first, "running_receipt": stop["status"],
                        "cancelled": True, "deduplicated": True, "local_outage": states[2]["status"],
                        "acceptance": states[2].get("acceptance"), "transport": "mcpServer/tool/call"}
        finally:
            require(config.read_bytes() == applied, "Lab configuration changed during outage test")
            config.write_bytes(original)


def codex(project: Path, home: Path, env: dict[str, str], python: Path, record: Record,
          snapshot: Path | None, live: bool, legacy: bool) -> None:
    with control(project, env) as (channel, thread):
        for job in (record["compact_stdio"]["cancelled"], record["codex_queue"]["queued"],
                    record["codex_queue"]["running"]):
            state = native.call(channel, thread, "research_status", job_id=job)
            require(state["status"] == "CANCELLED", "Cancelled job was lost on reconnect")
        record["cancelled_after_reconnect"] = True
        if not legacy:
            record["peer_services"] = {}
            for name in (native.EVIDENCE, native.LAB):
                data = native.codex_catalog(channel, thread, name)
                data["calls"] = native.checks(
                    name, lambda tool, server=name, **kw: native.call(
                        channel, thread, tool, server=server, **kw,
                    ),
                )
                record["peer_services"][name] = data
            lab = native.call(channel, thread, "lab_job_status", server=native.LAB, job_id=job)
            require(lab["job_id"] == job and lab["status"] == "FAILED"
                    and lab["diagnostics"] == ["unknown or expired job in this server"],
                    "A market job leaked into the independent experiment manager")
            record["job_isolation"] = {"job_id": job, "agent": "CANCELLED",
                                       "lab": "FAILED", "diagnostic": lab["diagnostics"][0]}
        if snapshot:
            if "migration" in record:
                require(checked_report(home / "reports" / snapshot.name) == record["snapshot_sha256"],
                        "Migrated study changed during host checks")
            else:
                import_report(snapshot, home, record["snapshot_sha256"])
            record["history"] = verify_study(
                channel, thread, home, python, env, snapshot.name, legacy,
            )
            require(checked_report(snapshot) == record["snapshot_sha256"], "Archive was changed")
        if live:
            state = submit(channel, thread)
            record["public_request"] = job_receipt(state)
            if state["status"] == "READY" and state["acceptance"] == "REAL_DATA":
                record["public_study"] = verify_study(
                    channel, thread, home, python, env, state["run_id"], legacy,
                )
                if snapshot and not legacy and record["history"]["cutoff"] != state["cutoff"]:
                    ids = [snapshot.name, state["run_id"]]
                    comparison = native.call(
                        channel, thread, "compare_studies", server=native.EVIDENCE, run_ids=ids,
                    )
                    require(comparison["status"] == "NOT_COMPARABLE"
                            and comparison["comparable"] is False and comparison["deltas"] is None
                            and "cutoff" in comparison["differences"]
                            and [row["run_id"] for row in comparison["runs"]] == ids,
                            "A comparison crossed different research cutoffs")
                    record["different_cutoffs"] = {
                        "run_ids": ids, "status": comparison["status"],
                        "differences": comparison["differences"], "deltas": None,
                    }
        history = native.call(channel, thread, "get_signal_history")
        require(history["status"] == "NOT_CONFIGURED" and not history["signals"],
                "Unexpected frozen forward history")
        record["signal_history"] = history["status"]
        forward = native.call(channel, thread, "get_forward_performance")
        require(forward["broker_enabled"] is False and forward["signal_count"] == 0,
                "Unexpected forward signal or broker status")
        record["forward"] = {k: forward[k] for k in ("signal_count", "status", "broker_enabled")}


async def transports(project: Path, env: dict[str, str], python: Path, version: str,
                     result: Record) -> None:
    config = tomllib.loads((project / ".codex/config.toml").read_text("utf-8-sig"))
    server = config["mcp_servers"]["alphamosaic"]
    require(Path(server["args"][-1]) == Path(env["ALPHAMOSAIC_HOME"])
            and server["args"][-3:-1] == ["alphamosaic.mcp.agent", "--home"],
            "Generated project points to wrong home")
    result["compact_stdio"] = await offline_queue(server, project, env, version)
    full = StdioServerParameters(command=str(python), cwd=str(project), env=env,
                                 args=["-I", "-m", "alphamosaic.cli.app", "mcp", "serve"])
    async with stdio_client(full) as streams, ClientSession(
        *streams, read_timeout_seconds=90,
    ) as client:
        result["full_stdio"] = await inventory(client, False, version)
    for name, compact in (("compact", True), ("full", False)):
        report = await http_probe(python, project, env, compact, version)
        require(report["tools"] == result[name + "_stdio"]["tools"], "Transport catalogs differ")
        result[name + "_http"] = report


def unmanaged_settings(project: Path, legacy: bool, *, connected: bool) -> Record:
    """OpenCode can add $schema to a fresh project. Preserve it across disconnect."""
    result = {}
    for host, section in (("claude", "mcpServers"), ("opencode", "mcp")):
        cfg = native.json_settings(project, host)
        group = cfg.get(section, {})
        entries = group.get("servers", group) if host == "opencode" else group
        for name in native.servers(legacy):
            require((name in entries) == connected,
                    f"Unexpected managed entry before or after disconnect: {host}/{name}")
            entries.pop(name, None)
        if not entries and entries is not group:
            group.pop("servers")
        if not group:
            cfg.pop(section, None)
        result[host] = cfg
    return result


def migrate_project(
    previous: Path, bundle: Path, python: Path, project: Path, home: Path,
    env: dict[str, str], request: list[str], snapshot: Path | None = None,
    snapshot_digest: str | None = None,
) -> Record:
    """Exercise real 0.7 -> suite -> compact -> suite transitions in this fresh lab."""
    require(previous.is_file() and previous.suffix == ".pyz", "Expected a trusted prior .pyz")
    marker = home / "migration-check.txt"
    with marker.open("xb") as handle:
        handle.write(b"Keep this research folder.\n")
    original = fingerprint(marker)
    initial = (project / ".codex/config.toml").read_bytes()
    old_command = [str(python), "-I", "-X", "utf8", str(previous.resolve()),
                   "--project", str(project), "--host", "all"]
    result: Record = {"previous_pyz_sha256": fingerprint(previous), "marker_sha256": original}
    first: Record | None = None
    imported: Path | None = None
    for label, command in (
        ("previous", old_command),
        ("upgrade", request),
        # Selecting one existing host must keep its peers and shared skills consistent.
        ("compact", [*request[:-1], "codex", "--compact"]),
        ("restored", request),
    ):
        receipt = json.loads(native.run(command, project, env, 600))
        proof = native.verify_configuration(
            project, home, receipt, previous if label == "previous" else bundle,
            legacy=label == "previous", compact=label == "compact",
        )
        if snapshot and label == "previous":
            if not snapshot_digest:
                raise native.ProbeFailure("The prior study needs a trusted digest")
            imported = import_report(snapshot, home, snapshot_digest)
            result["restored_run_id"] = imported.name
        if imported is not None:
            proof["study_sha256"] = checked_report(imported)
            require(proof["study_sha256"] == snapshot_digest, "A transition changed the study")
        require(fingerprint(marker) == original, "A transition changed existing research")
        require((project / ".codex/config.toml").read_bytes().startswith(initial),
                "A transition changed existing Codex settings")
        for directory in (".agents", ".claude"):
            names = {
                path.parent.name for path in (project / directory / "skills").glob("*/SKILL.md")
            }
            require(names == set(proof["skills"]), "Unexpected skill files after transition")
        if label == "upgrade":
            first = proof
        elif label == "restored":
            require(proof == first, "Restoring the suite changed a release component")
        result[label] = proof
    return result


def run(args: argparse.Namespace, result: Record) -> None:
    root, release = args.output.resolve(), args.release.resolve()
    cmd = str(release / "AlphaMosaic.cmd")
    manifest = json.loads((release / "release.json").read_bytes())
    version = manifest["version"]
    result.update(version=version, release_sha256=fingerprint(release / "release.json"),
                  pyz_sha256=manifest["sha256"][f"alphamosaic-agent-{version}.pyz"],
                  wheel_sha256=manifest["sha256"][f"alphamosaic-{version}-py3-none-any.whl"])
    project = root / "研究 项目"
    project.mkdir()
    env = native.isolated_environment(root / "home")
    env.pop("ALPHAMOSAIC_HOME")
    env.update(UV_LINK_MODE="hardlink", UV_OFFLINE="1",
               UV_CACHE_DIR=subprocess.check_output(["uv", "cache", "dir"], text=True).strip(),
               UV_PYTHON_INSTALL_DIR=subprocess.check_output(["uv", "python", "dir"], text=True).strip(),
               ALPHAMOSAIC_WINDOWS_ROOT=str(root / "runtime"))
    native.configure_hosts(project, env, args.live)
    config = project / ".codex/config.toml"
    config.parent.mkdir()
    original = b"# Keep this preexisting project comment.\n"
    config.write_bytes(original)
    shared = ["--project", str(project)]
    result["stage"] = "doctor"
    doctor = json.loads(native.run([cmd, "--offline", "doctor", *shared], project, env, 600))
    python = Path(doctor["python"])
    require(doctor["version"] == version and python.is_relative_to(root)
            and Path(doctor["code"]).is_relative_to(root), "Unexpected wheel import")
    result["stage"] = "connect"
    request = [cmd, "--offline", "connect", *shared, "--host", "all"]
    bundle = release / f"alphamosaic-agent-{version}.pyz"
    if args.previous:
        result["stage"] = "upgrade"
        prior_home = Path(doctor["home"]).resolve()
        require(prior_home.is_relative_to(root / "home"), "Migration must stay in this lab")
        result["migration"] = migrate_project(
            args.previous, bundle, python, project, prior_home, env, request,
            args.snapshot, args.snapshot_sha256,
        )
        result["stage"] = "connect"
    receipt = json.loads(native.run(request, project, env, 600))
    home = Path(receipt["research_home"]).resolve()
    require(home.is_relative_to(root) and home == Path(doctor["home"])
            and set(receipt["hosts"]) == set(native.HOSTS), "Connector and terminal differ")
    result["shared_home"] = True
    repeated = (receipt if args.previous
                else json.loads(native.run(request, project, env, 600)))
    require(not repeated["changed"], "Repeat connect unexpectedly changed the project")
    result["idempotent"] = True
    result["stage"] = "project_profiles"
    result["configuration"] = native.verify_configuration(
        project, home, receipt, bundle, legacy=args.legacy,
    )
    require(result["configuration"]["wheel_sha256"] == result["wheel_sha256"],
            "Installed MCP commands do not use the release wheel")
    result["hosts"] = {}
    restored = result.get("migration", {}).get("restored_run_id")
    for name in native.HOSTS:
        result["stage"] = name
        result["hosts"][name] = native.probe(
            name, project, env, None, home=home, legacy=args.legacy, restored_run=restored,
        )
        print(name, result["hosts"][name]["status"], flush=True)
    result["stage"] = "agent_smoke"
    result["agent_smoke"] = json.loads(native.run(
        [str(python), "-I", str(Path(agent_smoke.__file__).resolve()), *shared], project, env, 180,
    ))
    for name in native.HOSTS:
        first = result["hosts"][name]
        if first.get("status") == "FAILED" and "deadline exceeded" in first.get("reason", ""):
            # A cold client can spend its first minute preparing the generated
            # MCP command. Retain that observation and retry once after warm-up.
            result["hosts"][name] = {
                **native.probe(
                    name, project, env, None, home=home, legacy=args.legacy, restored_run=restored,
                ),
                "first_attempt": first,
            }
            print(name, "after warm-up", result["hosts"][name]["status"], flush=True)
    result["stage"] = "transports"
    print(result["stage"], flush=True)
    env["ALPHAMOSAIC_HOME"] = str(home)
    asyncio.run(transports(project, env, python, version, result))
    result["stage"] = "codex_queue"
    print(result["stage"], flush=True)
    result["codex_queue"] = codex_queue(project, env)
    result["stage"] = "codex_calls"
    print(result["stage"], flush=True)
    codex(project, home, env, python, result, args.snapshot, args.live, args.legacy)
    result["stage"] = "disconnect"
    expected = unmanaged_settings(project, args.legacy, connected=True)
    removed = json.loads(native.run([cmd, "--offline", "disconnect", *shared, "--host", "all"],
                                    project, env, 120))
    require(removed["status"] == "DISCONNECTED" and config.read_bytes() == original
            and home.is_dir(), "Unrelated project settings or evidence not preserved")
    require(unmanaged_settings(project, args.legacy, connected=False) == expected,
            "Disconnect modified settings owned by a host")
    require(not any((project / root / "skills" / name / "SKILL.md").exists()
                    for root in (".agents", ".claude") for name in native.skills(args.legacy)),
            "A managed skill remained after disconnection")
    if args.previous:
        require(fingerprint(home / "migration-check.txt") == result["migration"]["marker_sha256"],
                "Disconnect changed existing research")
        result["migration"]["preserved_after_disconnect"] = True
    for key in ("history", "public_study"):
        if key in result:
            row = result[key]
            require(checked_report(home / "reports" / row["run_id"]) == row["manifest_sha256"],
                    "Disconnect changed a verified study")
            row["preserved_after_disconnect"] = True
    result["host_metadata_preserved"] = True
    result["disconnected"] = True
    result["stage"] = "complete"
    result["status"] = "PASS" if (all(h["status"] == "PASS" for h in result["hosts"].values())
                                  and (not args.live or "public_study" in result)) else "PARTIAL"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New private lab")
    parser.add_argument("--snapshot", type=Path, help="Approved immutable report directory")
    parser.add_argument("--snapshot-sha256", help="Trusted SHA-256 of the snapshot's sha256.json")
    parser.add_argument("--live", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy", action="store_true", help="Verify the 0.7 single-server bundle")
    mode.add_argument("--previous", type=Path, help="Trusted prior .pyz for an upgrade / compact check")
    args = parser.parse_args()
    if not __debug__ or sys.platform != "win32" or bool(args.snapshot) != bool(args.snapshot_sha256):
        parser.error("Use Windows Python without -O. Supply snapshot and digest together.")
    args.output.mkdir(parents=True, exist_ok=False)
    result = {
        "status": "FAIL", "stage": "initial", "run_id": uuid4().hex,
        "start_utc": datetime.now(UTC).isoformat(), "snapshot_sha256": args.snapshot_sha256,
        "requested_public_history": args.live, "model_turns": "NOT_RUN", "legacy": args.legacy,
        "automatic_skill_choice": "NOT_VERIFIED", "remote_chatgpt": "NOT_VERIFIED",
    }
    try:
        run(args, result)
    except Exception as exc:
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        result["error"] = str(exc) if isinstance(exc, native.ProbeFailure) else type(exc).__name__
    result["end_utc"] = datetime.now(UTC).isoformat()
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: result.get(k) for k in ("run_id", "stage", "status", "error")}))
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
