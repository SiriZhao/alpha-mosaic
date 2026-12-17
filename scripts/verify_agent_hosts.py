"""Install into a disposable project and check native CLI discovery without model turns.

Run with Python 3.12 and uv. Dependency installation and --live may need a network.
Never send a prompt, read a user's host settings, approve an existing project,
or print raw CLI responses (they can include account metadata).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("codex", "claude", "opencode")
TOOLS = {
    "research_start",
    "research_status",
    "research_evidence",
    "research_recall",
    "research_note",
    "cancel_queued_job",
    "get_signal_history",
    "get_forward_performance",
    "evaluate_forward",
}


class ProbeFailure(Exception):
    """An error safe to include in the result, without raw host output."""


def isolated_environment(home: Path) -> dict[str, str]:
    keep = (
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "LANG",
        "LC_ALL",
    )
    env = {k: os.environ[k] for k in keep if k in os.environ}
    dirs = {
        "HOME": "",
        "USERPROFILE": "",
        "APPDATA": "appdata",
        "LOCALAPPDATA": "local",
        "TEMP": "tmp",
        "TMP": "tmp",
        "TMPDIR": "tmp",
        "XDG_DATA_HOME": "data",
        "XDG_CONFIG_HOME": "config",
        "XDG_CACHE_HOME": "cache",
        "XDG_STATE_HOME": "state",
        "CODEX_HOME": ".codex",
        "CLAUDE_CONFIG_DIR": ".claude",
        "ALPHAMOSAIC_HOME": "research",
        "UV_CACHE_DIR": "local/uv/cache" if os.name == "nt" else "cache/uv",
        "UV_PYTHON_INSTALL_DIR": "appdata/uv/python" if os.name == "nt" else "data/uv/python",
    }
    for key, name in dirs.items():
        path = home / name
        path.mkdir(parents=True, exist_ok=True)
        env[key] = str(path)
    env.update(
        UV_NO_CONFIG="1",
        UV_KEYRING_PROVIDER="disabled",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        NO_COLOR="1",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        DISABLE_TELEMETRY="1",
        DISABLE_AUTOUPDATER="1",
        OPENCODE_DISABLE_AUTOUPDATE="1",
        OPENCODE_DISABLE_MODELS_FETCH="1",
        OPENCODE_DISABLE_DEFAULT_PLUGINS="1",
        # Prove that OpenCode can discover .agents even when .claude also exists.
        OPENCODE_DISABLE_CLAUDE_CODE_SKILLS="1",
        OPENCODE_DISABLE_CLAUDE_CODE="1",
    )
    return env


def configure_hosts(project: Path, env: dict[str, str], live: bool) -> None:
    endpoint = "http://127.0.0.1:1"
    env.update(
        HTTP_PROXY=endpoint,
        HTTPS_PROXY=endpoint,
        ALL_PROXY=endpoint,
        NO_PROXY="127.0.0.1,localhost" + (",getmarkethistory.com" if live else ""),
        OPENAI_BASE_URL=endpoint,
        ANTHROPIC_BASE_URL=endpoint,
    )
    # Only the new empty lab is trusted. Avoid Codex's default provider preconnect.
    config = Path(env["CODEX_HOME"]) / "config.toml"
    with config.open("x", encoding="utf-8") as out:
        out.write(
            'model_provider = "offline_probe"\n[model_providers.offline_probe]\n'
            'name = "Offline Probe"\nbase_url = "http://127.0.0.1:1/v1"\n'
            'wire_api = "responses"\nsupports_websockets = false\n'
            "[analytics]\nenabled = false\n"
            f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
        )


@contextmanager
def launch(cmd: list[str], project: Path, env: dict[str, str]) -> Iterator[subprocess.Popen[str]]:
    """Bound every child lifetime, including the CLI's MCP subprocess on timeout."""
    with subprocess.Popen(
        cmd,
        cwd=project,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=os.name != "nt",
    ) as process:
        try:
            yield process
        finally:
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                        env=env,
                        cwd=project,
                        capture_output=True,
                        timeout=10,
                    )
                else:
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)


def run(cmd: list[str], project: Path, env: dict[str, str], timeout: float = 45) -> str:
    with launch(cmd, project, env) as process:
        stdout, _ = process.communicate(timeout=timeout)
        if process.returncode:
            raise ProbeFailure(f"{Path(cmd[0]).stem} exited {process.returncode}")
        return stdout


class ControlChannel:
    """Only CLI control messages. No user prompts, model turns or permission responses."""

    def __init__(self, process: subprocess.Popen[str], host: str):
        self.process = process
        self.host = host
        self.responses: Queue[dict[str, Any] | None] = Queue()
        self.deadline = time.monotonic() + 60
        self.sequence = 0
        Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        try:
            for line in self.process.stdout:
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(message, dict):
                    self.responses.put(message)
        finally:
            self.responses.put(None)

    def _send(self, payload: dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(payload) + "\n")
        self.process.stdin.flush()

    def request(self, method: str, **params: Any) -> dict[str, Any]:
        self.sequence += 1
        if self.host == "codex":
            self._send({"id": self.sequence, "method": method, "params": params})
        else:
            self._send(
                {
                    "type": "control_request",
                    "request_id": str(self.sequence),
                    "request": {"subtype": method, **params},
                }
            )
        while time.monotonic() < self.deadline:
            try:
                obj = self.responses.get(timeout=max(0.01, self.deadline - time.monotonic()))
            except Empty:
                break
            if obj is None:
                raise ProbeFailure(f"{method} closed before response")
            if self.host == "codex" and obj.get("id") == self.sequence:
                if "error" in obj:
                    raise ProbeFailure(f"{method} RPC error {obj['error'].get('code')}")
                if method == "initialize":
                    self._send({"method": "initialized"})
                return obj["result"]
            if self.host == "claude" and obj.get("type") == "control_response":
                response = obj["response"]
                if response["request_id"] == str(self.sequence):
                    if response.get("subtype") != "success":
                        raise ProbeFailure(f"{method} SDK error")
                    return response["response"]
        raise ProbeFailure(f"{method} deadline exceeded")


def inventory(report: dict[str, Any], tools: set[str]) -> None:
    report["tool_count"] = len(tools)
    if not TOOLS <= tools:
        raise ProbeFailure("Unexpected MCP agent tool inventory")
    report["mcp"] = "CONNECTED"


def call(channel: ControlChannel, tid: str, tool: str, **arguments: Any) -> dict[str, Any]:
    result = channel.request(
        "mcpServer/tool/call", threadId=tid, server="alphamosaic", tool=tool, arguments=arguments
    )
    content = result.get("structuredContent")
    if result.get("isError") is not False or not isinstance(content, dict):
        raise ProbeFailure(f"{tool} did not return a successful structured result")
    return content


def compact_size(data: dict[str, Any]) -> int:
    return len(
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    )


def verify_refs(files: dict[str, Any], refs: list[str]) -> None:
    if not refs:
        raise ProbeFailure("Missing evidence references")
    for ref in refs:
        name, pointer = ref.split("#", 1)
        if name not in files or not pointer.startswith("/"):
            raise ProbeFailure("Invalid local evidence pointer")
        value = files[name]
        for key in pointer[1:].split("/"):
            value = value[int(key)] if isinstance(value, list) else value[key]


def live_study(channel: ControlChannel, tid: str, home: Path, summary: dict[str, Any]) -> None:
    """Opt-in, short history only. Keep measurements and pointers, never response dumps."""
    channel.deadline = time.monotonic() + 180
    symbols = ["AAPL", "MSFT", "JPM"]
    start = call(channel, tid, "research_start", symbols=symbols, extended=False, freeze=False)
    if start.get("status") != "QUEUED":
        raise ProbeFailure("research_start did not queue the requested study")
    summary.update(job_id=start["job_id"], symbols=symbols, extended=False, freeze=False, polls=0)
    while True:
        state = call(channel, tid, "research_status", job_id=start["job_id"])
        summary["polls"] += 1
        summary["job_status"] = state["status"]
        if state["status"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(min(2, 0.25 * summary["polls"]))
    run_id = state.get("run_id", "")
    if state["status"] not in {"READY", "DEGRADED"} or not re.fullmatch("[a-f0-9]{32}", run_id):
        raise ProbeFailure("research_status did not return an identifiable study")
    summary.update(
        run_id=run_id,
        cutoff=state["cutoff"],
        acceptance=state["acceptance"],
        study_status=state["study_status"],
        evidence={},
    )
    folder = home / "reports" / run_id
    if not folder.resolve().is_relative_to(home):
        raise ProbeFailure("Study escaped the isolated research home")
    files = {
        name: json.loads((folder / name).read_bytes()) for name in ("study.json", "report.json")
    }
    if (
        files["study.json"]["run_id"] != run_id
        or files["report.json"]["report"]["run_id"] != run_id
    ):
        raise ProbeFailure("Saved snapshot does not match the tool receipt")
    summary["bundle"] = folder.relative_to(ROOT).as_posix()
    complete = state["study_status"] == "COMPLETED" and state["acceptance"] == "REAL_DATA"
    sections = [
        "overview",
        *(f"stock:{symbol}" for symbol in symbols),
        "portfolio",
        "strategy",
        "sources",
    ]
    for key in sections:
        section, _, symbol = key.partition(":")
        args = {"symbol": symbol} if symbol else {}
        data = call(channel, tid, "research_evidence", run_id=run_id, section=section, **args)
        size = compact_size(data)
        entry = {
            "status": data["status"],
            "compact_utf8_bytes": size,
            "evidence_refs": data.get("evidence_refs", []),
        }
        summary["evidence"][key] = entry
        if (
            size > 8192
            or data.get("run_id") != run_id
            or data.get("cutoff") != state["cutoff"]
            or data.get("broker_enabled") is not False
            or data.get("acceptance") != state["acceptance"]
            or data.get("citation") != key
        ):
            raise ProbeFailure(f"{key} evidence boundary failed")
        verify_refs(files, entry["evidence_refs"])
        complete &= data["status"] == "READY"
        if section == "overview":
            entry["ranking"] = [row["ticker"] for row in data["ranking"]]
            entry["scan_status"] = data["scan_status"]
            entry["exclusions"] = list(data["exclusions"])
            if data["universe"] != symbols or data["freeze_requested"] or data["frozen_signal_ids"]:
                raise ProbeFailure("Study changed the requested universe or froze a paper signal")
            complete &= set(entry["ranking"]) == set(symbols)
        elif section == "stock":
            snapshot = data.get("snapshot") or {}
            entry.update(
                session=snapshot.get("session"),
                data_quality=snapshot.get("data_quality"),
                source=snapshot.get("source"),
                adjustment_policy=snapshot.get("adjustment_policy"),
            )
            complete &= (
                data.get("symbol") == symbol
                and entry["data_quality"] in {"HISTORICAL", "REAL", "DELAYED"}
                and bool(snapshot.get("close"))
                and data["factors"].get("momentum_63d") is not None
            )
        elif section == "portfolio":
            entry["risk"] = data["portfolio"]["status"]
            complete &= entry["risk"] == "COMPUTED"
        elif section == "strategy":
            walk = data.get("walk_forward") or {}
            entry.update(
                replay_status=data.get("replay_status"),
                observations=data.get("observations"),
                fills=data.get("fill_count"),
                benchmarks=sorted(data["benchmarks"]),
                walk_forward=walk.get("status"),
                reason=walk.get("reason"),
            )
            complete &= entry["replay_status"] == "COMPLETED" and bool(data.get("metrics"))
        elif section == "sources":
            entry["providers"] = [
                {k: row[k] for k in ("symbol", "source", "status", "row_count", "data_quality")}
                for row in data["sources"]
            ]
    recalled = call(channel, tid, "research_recall")
    matches = [row for row in recalled.get("studies", []) if row["run_id"] == run_id]
    summary["recall"] = {
        "status": recalled["status"],
        "matched": len(matches),
        "compact_utf8_bytes": compact_size(recalled),
    }
    if (
        len(matches) != 1
        or matches[0]["cutoff"] != state["cutoff"]
        or matches[0]["universe"] != symbols
    ):
        raise ProbeFailure("research_recall did not recover the matching study")
    scenario = call(channel, tid, "research_scenario", run_id=run_id, slippage_bps=10)
    summary["scenario"] = {
        "status": scenario["status"],
        "compact_utf8_bytes": compact_size(scenario),
        "evidence_refs": scenario.get("evidence_refs", []),
        "versions": scenario.get("versions"),
    }
    if (
        scenario.get("run_id") != run_id
        or scenario.get("cutoff") != state["cutoff"]
        or scenario.get("broker_enabled") is not False
        or scenario.get("universe") != symbols
    ):
        raise ProbeFailure("research_scenario did not use the original snapshot")
    verify_refs(files, summary["scenario"]["evidence_refs"])
    baseline, alternative = scenario["baseline"], scenario["scenario"]
    summary["scenario"].update(
        baseline_slippage_bps=baseline["parameters"]["slippage_bps"],
        scenario_slippage_bps=alternative["parameters"]["slippage_bps"],
        observations=alternative.get("observations"),
    )
    if scenario["status"] == "READY":
        if (
            alternative["parameters"]["slippage_bps"] != 10
            or baseline["observations"] != alternative["observations"]
            or not math.isclose(
                alternative["net_return_after_costs"] - baseline["net_return_after_costs"],
                scenario["delta"]["net_return_after_costs"],
                abs_tol=1e-12,
            )
        ):
            raise ProbeFailure("Scenario comparison did not reconcile")
        summary["scenario"]["delta_reconciled"] = True
    summary["status"] = "PASS" if complete and scenario["status"] == "READY" else "PARTIAL"


def codex(
    channel: ControlChannel, project: Path, report: dict[str, Any], live_home: Path | None
) -> None:
    info = channel.request(
        "initialize",
        clientInfo={"name": "alphamosaic_probe", "version": "1"},
        capabilities={"experimentalApi": True},
    )
    if Path(info["codexHome"]).resolve() != project.parent / "home/.codex":
        raise ProbeFailure("Codex did not honor the isolated home")
    roots = channel.request("skills/list", cwds=[str(project)], forceReload=True)
    expected = project / ".agents/skills/alphamosaic/SKILL.md"
    if not any(
        item["name"] == "alphamosaic"
        and item.get("enabled")
        and Path(item["path"]).resolve() == expected
        for group in roots["data"]
        for item in group["skills"]
    ):
        raise ProbeFailure("Project skill missing or disabled")
    report["skill"] = "skills/list"
    thread = channel.request("thread/start", cwd=str(project), ephemeral=True, sandbox="read-only")
    tid = thread["thread"]["id"]
    response = channel.request("mcpServerStatus/list", serverName="alphamosaic", threadId=tid)
    inventory(
        report,
        {tool for s in response["data"] if s["name"] == "alphamosaic" for tool in s["tools"]},
    )
    for tool in ("research_recall", "get_forward_performance"):
        payload = call(channel, tid, tool)
        if tool == "research_recall" and (
            payload.get("status") != "READY" or payload.get("studies") != []
        ):
            raise ProbeFailure("Expected empty study history in the new project")
        if tool == "get_forward_performance" and payload.get("broker_enabled") is not False:
            raise ProbeFailure("Missing research-only safety boundary")
        report["calls"][tool] = payload.get("status")
    report["broker_enabled"] = False
    if live_home is not None:
        report["live"] = {"status": "FAILED"}
        live_study(channel, tid, live_home, report["live"])


def claude(channel: ControlChannel, report: dict[str, Any]) -> None:
    init = channel.request("initialize")
    if not any(row["name"] == "alphamosaic" for row in init["commands"]):
        raise ProbeFailure("Project skill missing from SDK commands")
    report["skill"] = "initialize.commands"
    while True:
        servers = channel.request("mcp_status")["mcpServers"]
        server = next((s for s in servers if s["name"] == "alphamosaic"), None)
        if server and server["status"] == "connected":
            inventory(report, {t["name"] for t in server["tools"]})
            return
        if server and server["status"] in {"disabled", "failed", "needs-auth"}:
            raise ProbeFailure("Claude SDK could not connect to the project MCP server")
        time.sleep(0.5)


def probe(host: str, project: Path, env: dict[str, str], live_home: Path | None) -> dict[str, Any]:
    report: dict[str, Any] = {
        "status": "NOT_RUN",
        "skill": None,
        "mcp": "NOT_VERIFIED",
        "calls": {},
    }
    binary = shutil.which(host)
    if not binary:
        return {**report, "reason": "CLI not installed"}
    try:
        version = run([binary, "--version"], project, env)
        match = re.search(r"\d+\.\d+\.\d+", version)
        report["version"] = match.group() if match else None
        if host == "opencode":
            skills = json.loads(run([binary, "debug", "skill"], project, env))
            expected = project / ".agents/skills/alphamosaic/SKILL.md"
            if not any(
                row["name"] == "alphamosaic" and Path(row["location"]).resolve() == expected
                for row in skills
            ):
                raise ProbeFailure("OpenCode did not find the .agents skill")
            report["skill"] = "debug skill"
            listing = run([binary, "mcp", "list"], project, env)
            plain = re.sub(r"\x1b\[[0-9;]*m", "", listing)
            if not re.search(r"\balphamosaic[ \t]+connected\b", plain, flags=re.I):
                raise ProbeFailure("OpenCode did not report an active AlphaMosaic MCP server")
            report["mcp"] = "CONNECTED"
        else:
            args = (
                ["app-server", "--stdio"]
                if host == "codex"
                else [
                    "-p",
                    "--input-format",
                    "stream-json",
                    "--output-format",
                    "stream-json",
                    "--verbose",
                    "--no-session-persistence",
                    "--setting-sources",
                    "project,local",
                ]
            )
            with launch([binary, *args], project, env) as process:
                channel = ControlChannel(process, host)
                if host == "codex":
                    codex(channel, project, report, live_home)
                else:
                    claude(channel, report)
            if process.returncode:
                raise ProbeFailure("Native control channel exited abnormally")
        report["status"] = report.get("live", {}).get("status", "PASS")
    except (
        ProbeFailure,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        subprocess.SubprocessError,
    ) as exc:
        report.update(
            status="FAILED",
            reason=str(exc) if isinstance(exc, ProbeFailure) else type(exc).__name__,
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, help="Exercise the built .pyz instead of install.py")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use Codex MCP to research AAPL MSFT JPM with public short history",
    )
    args = parser.parse_args()
    installer = args.bundle.resolve() if args.bundle else ROOT / "install.py"
    if not installer.is_file() or (args.bundle and installer.suffix != ".pyz"):
        parser.error("Expected an existing installer or .pyz release bundle")
    lab = ROOT / "runtime/host-lab" / uuid4().hex[:12]
    project = lab / "project"
    lab.mkdir(parents=True, exist_ok=False)
    project.mkdir()
    env = isolated_environment(lab / "home")
    result: dict[str, Any] = {
        "started": datetime.now(UTC).isoformat(),
        "lab": lab.relative_to(ROOT).as_posix(),
        "installer": installer.name,
        "sha256": hashlib.sha256(installer.read_bytes()).hexdigest(),
        "model_turns": "NOT_RUN",
        "scope": "CLI skill discovery and MCP connection; calls only where listed",
        "hosts": {},
        "installation": "NOT_RUN",
        "status": "FAILED",
        "live_requested": args.live,
    }
    try:
        run(["git", "init", "--quiet"], project, env)
        uv = ["uv", "run", "--no-project"]
        uv += ["--python", "3.12", "python"] if args.bundle else ["--script"]
        setup = run(
            [*uv, str(installer), "--host", "all", "--project", str(project)], project, env, 360
        )
        receipt = json.loads(setup)
        if (
            receipt.get("status") != "CONNECTED"
            or set(receipt["hosts"]) != set(HOSTS)
            or not Path(receipt["research_home"]).resolve().is_relative_to(lab)
        ):
            raise ProbeFailure("Installer receipt did not identify all isolated project hosts")
        result["installation"] = "PASS"
        configure_hosts(project, env, args.live)
        live_home = Path(receipt["research_home"]).resolve() if args.live else None
        for host in HOSTS:
            result["hosts"][host] = probe(host, project, env, live_home)
        result["status"] = (
            "PASS" if all(r["status"] == "PASS" for r in result["hosts"].values()) else "PARTIAL"
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ProbeFailure,
        subprocess.SubprocessError,
    ) as exc:
        result["reason"] = str(exc) if isinstance(exc, ProbeFailure) else type(exc).__name__
    result["finished"] = datetime.now(UTC).isoformat()
    output = json.dumps(result, ensure_ascii=False, indent=2)
    (lab / "result.json").write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
