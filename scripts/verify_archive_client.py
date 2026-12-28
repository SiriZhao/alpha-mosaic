"""Windows-only Codex protocol acceptance for the shipped archive feature.

A new isolated project, blocked model endpoint, no paid model turns and no
paper freeze. CLI, MCP, and optional browser exports use one verified run.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import agent_smoke
import verify_agent_hosts as native

Record = dict[str, Any]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def same_export(report: Record, path: Path) -> None:
    with path.open(encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == len(report["annual"]) == 11
    for row, expected in zip(rows, report["annual"], strict=True):
        assert set(row) == set(expected)
        for col, value in row.items():
            assert math.isclose(float(value), expected[col], abs_tol=1e-11, rel_tol=0), (col, value)


def poll(channel: native.ControlChannel, tid: str, job: str, cancel: bool = False) -> Record:
    deadline = time.monotonic() + 900
    requested = False
    seen = set()
    while time.monotonic() < deadline:
        state = native.call(channel, tid, "research_status", job_id=job)
        stage = state.get("progress")
        if stage and stage not in seen:
            seen.add(stage)
            if len(seen) % 20 == 1:
                print(stage, flush=True)
        if state["status"] not in {"QUEUED", "RUNNING"}:
            assert state["status"] == ("CANCELLED" if cancel else "READY"), state
            return {**state, "progress_samples": len(seen)}
        if cancel and stage and not requested:
            response = native.call(channel, tid, "cancel_queued_job", job_id=job)
            assert response["status"] == "CANCEL_REQUESTED"
            requested = True
        time.sleep(0.5)
    raise TimeoutError("archive study")


def run(args: argparse.Namespace, receipt: Record) -> None:
    root = args.output.resolve()
    release = args.release.resolve()
    archive = args.archive.resolve()
    manifest = json.loads((release / "release.json").read_bytes())
    version = manifest["version"]
    pyz = release / f"alphamosaic-agent-{version}.pyz"
    wheel = release / f"alphamosaic-{version}-py3-none-any.whl"
    assert digest(pyz) == manifest["sha256"][pyz.name]
    assert digest(wheel) == manifest["sha256"][wheel.name]
    receipt.update(version=version, pyz_sha256=digest(pyz), wheel_sha256=digest(wheel))
    cli = str(release / "AlphaMosaic.cmd")
    project = root / "研究 Project"
    project.mkdir()
    env = native.isolated_environment(root / "home")
    env.pop("ALPHAMOSAIC_HOME")
    env.update(
        UV_OFFLINE="1",
        UV_LINK_MODE="hardlink",
        UV_CACHE_DIR=subprocess.check_output(["uv", "cache", "dir"], text=True).strip(),
        UV_PYTHON_INSTALL_DIR=subprocess.check_output(["uv", "python", "dir"], text=True).strip(),
        ALPHAMOSAIC_WINDOWS_ROOT=str(root / "app"),
        ALPHAMOSAIC_ARCHIVE=str(archive),
        OPENBLAS_NUM_THREADS="1",
    )
    native.configure_hosts(project, env, False)
    native.run(["git", "init", "--quiet"], project, env)
    shared = ["--project", str(project)]
    receipt["stage"] = "connect"
    connection = json.loads(
        native.run([cli, "--offline", "connect", *shared, "--host", "codex"], project, env, 360)
    )
    home = Path(connection["research_home"]).resolve()
    assert home.is_relative_to(root) and connection["hosts"] == ["codex"]
    assert Path((home / "archive.txt").read_text("utf-8").strip()) == archive
    # Prove the generated project can reconnect using only its local configuration.
    env.pop("ALPHAMOSAIC_ARCHIVE")
    receipt["stage"] = "doctor"
    doctor = json.loads(native.run([cli, "--offline", "doctor", *shared], project, env, 600))
    assert Path(doctor["home"]) == home and Path(doctor["code"]).is_relative_to(root)
    assert doctor["version"] == version
    binary = shutil.which("codex")
    if not binary:
        raise native.ProbeFailure("Codex CLI unavailable")
    receipt["stage"] = "native handshake"
    with native.launch([binary, "app-server", "--stdio"], project, env) as proc:
        channel = native.ControlChannel(proc, "codex")
        channel.deadline = time.monotonic() + 1800
        info = channel.request(
            "initialize",
            clientInfo={"name": "archive_check", "version": "1"},
            capabilities={"experimentalApi": True},
        )
        assert Path(info["codexHome"]).resolve() == root / "home/.codex"
        skills = channel.request("skills/list", cwds=[str(project)], forceReload=True)
        assert any(
            item["name"] == "alphamosaic"
            and item["enabled"]
            and Path(item["path"]).resolve() == project / ".agents/skills/alphamosaic/SKILL.md"
            for group in skills["data"]
            for item in group["skills"]
        )
        tid = channel.request(
            "thread/start", cwd=str(project), ephemeral=True, sandbox="read-only"
        )["thread"]["id"]
        seen = channel.request("mcpServerStatus/list", serverName="alphamosaic", threadId=tid)
        tools = {n for row in seen["data"] if row["name"] == "alphamosaic" for n in row["tools"]}
        assert tools == agent_smoke.TOOLS
        receipt.update(tools=sorted(tools), skill="skills/list", mcp="mcpServer/tool/call")
        peers = channel.request("mcpServerStatus/list", serverName="alphamosaic-evidence", threadId=tid)
        assert {n for row in peers["data"] if row["name"] == "alphamosaic-evidence" for n in row["tools"]} == {
            "verify_study", "compare_studies", "archive_registry", "forward_calendar",
        }
        ids = []
        if args.run:
            receipt["stage"] = "copy of completed local run"
            source = args.run.resolve()
            assert re.fullmatch("[a-f0-9]{32}", source.name)
            assert all(not f.is_symlink() and not f.is_junction() for f in source.rglob("*"))
            backup = digest(source / "sha256.json")
            shutil.copytree(source, home / "archive-studies" / source.name)
            ids.append(source.name)
            receipt.update(source_manifest=backup)
        if args.start:
            receipt["stage"] = "archive start and cancel"

            def start(**extra: Any) -> str:
                job = native.call(channel, tid, "research_start", strategy="sp500_archive", **extra)
                assert job["status"] == "QUEUED", job
                return job["job_id"]

            first = start()
            assert first == start()
            receipt["cancellation"] = poll(channel, tid, first, True)
            item = native.call(channel, tid, "research_recall")["archive_runs"][0]
            assert item["status"] == "CANCELLED"
            receipt["stage"] = "resume via Codex"
            job = start(resume_archive=item["run_id"])
            result = poll(channel, tid, job)
            assert (
                result["run_id"] == item["run_id"]
                and result["acceptance"] == "HISTORICAL_RECONSTRUCTED"
            )
            ids.append(result["run_id"])
            receipt["completed"] = result
        assert ids
        history = native.call(channel, tid, "research_recall")["archive_runs"]
        assert set(ids) == {r["run_id"] for r in history if r["status"] == "READY"}
        receipt["comparisons"] = {}
        for run_id in ids:
            receipt["stage"] = "read archived study"
            table = {}
            receipt["comparisons"][run_id] = table
            base = home / "archive-studies" / run_id
            before = digest(base / "sha256.json")
            checked = native.call(channel, tid, "verify_study", server="alphamosaic-evidence", run_id=run_id)
            assert (checked["status"] == "READY" and checked["kind"] == "ARCHIVE"
                    and checked["acceptance"] == "HISTORICAL_RECONSTRUCTED"
                    and checked["benchmark_method"] == "SPTR" and checked["broker_enabled"] is False)
            receipt.setdefault("verified_archives", []).append(run_id)
            pending = native.call(
                channel, tid, "research_evidence", run_id=run_id, section="forward"
            )
            assert pending["status"] == "NOT_STARTED" and pending["automatic_unlock"] is False
            receipt["archive_forward"] = {
                k: pending[k]
                for k in (
                    "candidate",
                    "status",
                    "from",
                    "through",
                    "observations",
                    "automatic_unlock",
                )
            }
            for bp, drop in ((15, False), (20, False), (30, False), (30, True)):
                label = f"{bp}-drop-{int(drop)}"
                opts = ["--bp", str(bp)] + (["--exclude-top"] if drop else [])
                if bp == 15:
                    opts.append("--audit")
                receipt["stage"] = "cli " + label
                text = native.run(
                    [cli, "--offline", "cli", *shared, "archive-report", run_id, *opts],
                    project,
                    env,
                    180,
                )
                local = json.loads(text)
                receipt["stage"] = "codex " + label
                if bp == 15:
                    remote = native.call(
                        channel, tid, "research_evidence", run_id=run_id, section="archive"
                    )
                else:
                    remote = native.call(
                        channel,
                        tid,
                        "research_scenario",
                        run_id=run_id,
                        fee_bps=10,
                        slippage_bps=bp - 10,
                        exclude_top=drop,
                    )
                assert local == remote and local["run_id"] == run_id and local["one_way_bp"] == bp
                assert (
                    local["broker_enabled"] is False and local["alpha"] == "NO_DEMONSTRATED_ALPHA"
                )
                assert len(local["annual"]) == 11 and local["benchmark"] == "SPTR"
                assert (
                    Path(local["report"]).is_file()
                    and local["report_uri"] == (base / "index.html").as_uri()
                )
                assert {
                    "earnings_core",
                    "filing_strength",
                    "filing_strength_buffer",
                    "large_profit",
                    "core_quality",
                    "SPTR",
                    "SPY",
                    "SPY_BUY",
                } <= set(local["comparison"])
                size = native.compact_size(remote)
                assert size <= 8192, size
                if args.ui and args.run and run_id == args.run.name and drop:
                    same_export(local, args.ui)
                    receipt["ui_annual_cells"] = len(local["annual"]) * len(local["annual"][0])
                table[label] = {
                    "bytes": size,
                    "cli_equals_codex": True,
                    "candidate": local["strategy"],
                    "cagr": local["comparison"][local["strategy"]]["cagr"],
                    "exclude": local["comparison"][local["strategy"]]["exclude"],
                    "input_digest": local["input_digest"],
                }
                (root / f"{run_id}-{label}.json").write_text(text, encoding="utf-8")
            assert before == digest(base / "sha256.json")
        receipt["stage"] = "forward safety"
        assert native.call(channel, tid, "get_forward_performance")["signal_count"] == 0
        if args.run:
            assert digest(args.run / "sha256.json") == receipt["source_manifest"]
    assert proc.returncode == 0
    receipt.update(status="PASS", stage="finished", broker_enabled=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--start", action="store_true", help="Start, cancel and resume a new quick study"
    )
    parser.add_argument(
        "--run", type=Path, help="Copy and verify this existing study, leaving the original intact"
    )
    parser.add_argument("--ui", type=Path, help="CSV from the 30 bp exclusion view of --run")
    args = parser.parse_args()
    if not (args.start or args.run) or (args.ui and not args.run) or os.name != "nt":
        parser.error("Windows and --start or --run are required. --ui requires --run.")
    args.output.mkdir(parents=True, exist_ok=False)
    result: Record = {
        "status": "FAILED",
        "automatic_skill_selection": "NOT_VERIFIED",
        "model_turns": "NOT_RUN",
        "started": datetime.now(UTC).isoformat(),
    }
    try:
        run(args, result)
    finally:
        result["finished"] = datetime.now(UTC).isoformat()
        data = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        (args.output / "result.json").write_text(data, "utf-8")
        print(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
