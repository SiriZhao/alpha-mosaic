"""Install into a disposable project and check native CLI discovery without model turns.

Run with Python 3.12 and uv. Dependency installation and --live may need a network.
Never send a prompt, read a user's host settings, approve an existing project,
or print raw CLI responses (they can include account metadata).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import tomllib
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("codex", "claude", "opencode")
MAIN = "alphamosaic"
EVIDENCE = "alphamosaic-evidence"
LAB = "alphamosaic-lab"
SKILLS = (MAIN, "alphamosaic-archive", "alphamosaic-risk", "alphamosaic-review",
          "alphamosaic-lab", "alphamosaic-forward")
MISSING_RUN = "0" * 32
TOOLS = {
    "research_start",
    "research_status",
    "research_evidence",
    "research_scenario",
    "research_recall",
    "research_note",
    "cancel_queued_job",
    "get_signal_history",
    "get_forward_performance",
    "evaluate_forward",
}
CATALOGS = {
    MAIN: TOOLS,
    EVIDENCE: {"verify_study", "compare_studies", "archive_registry", "forward_calendar"},
    LAB: {
        "research_datasets", "research_experiments", "plan_research", "run_research_plan",
        "reconcile_research_plan", "research_plan_status", "research_plan_report",
        "run_research_experiment", "compare_research_experiments", "lab_job_status",
        "cancel_lab_job", "research_strategies", "research_plans", "register_study_dataset",
    },
}


def servers(legacy: bool) -> tuple[str, ...]:
    return (MAIN,) if legacy else tuple(CATALOGS)


def skills(legacy: bool) -> tuple[str, ...]:
    return (MAIN,) if legacy else SKILLS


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
        self.deadline = time.monotonic() + 150
        self.sequence = 0
        Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        try:
            for line in self.process.stdout:
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    if self.host == "stdio":
                        self.responses.put({"protocol_error": True})
                        return
                    continue
                if self.host == "stdio" and (
                    not isinstance(message, dict) or message.get("jsonrpc") != "2.0"
                ):
                    self.responses.put({"protocol_error": True})
                    return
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
        if self.host in {"codex", "stdio"}:
            envelope = {"jsonrpc": "2.0"} if self.host == "stdio" else {}
            self._send({**envelope, "id": self.sequence, "method": method, "params": params})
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
            if self.host == "stdio" and obj.get("protocol_error"):
                raise ProbeFailure("Unexpected non-protocol output on stdio")
            if self.host in {"codex", "stdio"} and obj.get("id") == self.sequence:
                if "error" in obj:
                    error = obj["error"]
                    code = error.get("code") if isinstance(error, dict) else None
                    suffix = f" {code}" if type(code) is int else ""
                    raise ProbeFailure(f"{method} RPC error{suffix}")
                if method == "initialize":
                    if self.host == "stdio":
                        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
                    else:
                        self._send({"method": "initialized"})
                return obj["result"]
            if self.host == "claude" and obj.get("type") == "control_response":
                response = obj["response"]
                if response["request_id"] == str(self.sequence):
                    if response.get("subtype") != "success":
                        raise ProbeFailure(f"{method} SDK error")
                    return response["response"]
        raise ProbeFailure(f"{method} deadline exceeded")


def inventory(name: str, tools: list[str]) -> dict[str, Any]:
    if len(set(tools)) != len(tools) or set(tools) != CATALOGS[name]:
        raise ProbeFailure(f"Unexpected {name} tool inventory")
    return {"status": "CONNECTED", "tool_count": len(tools), "tools": sorted(tools)}


def call(
    channel: ControlChannel, tid: str, tool: str, *, server: str = MAIN, **arguments: Any,
) -> dict[str, Any]:
    if server not in CATALOGS or tool not in CATALOGS[server]:
        raise ProbeFailure("Tool does not belong to the requested server")
    result = channel.request(
        "mcpServer/tool/call", threadId=tid, server=server, tool=tool, arguments=arguments
    )
    return structured(result, server, tool)


def structured(result: dict[str, Any], server: str, tool: str) -> dict[str, Any]:
    content = result.get("structuredContent")
    if result.get("isError", False) is not False or not isinstance(content, dict):
        raise ProbeFailure(f"{server}/{tool} did not return a successful structured result")
    return content


def json_settings(project: Path, host: str) -> dict[str, Any]:
    """Use the connector's JSONC rules, including host-added $schema and trailing commas."""
    from install import json_plain, unique_object

    path = project / (".mcp.json" if host == "claude" else "opencode.json")
    if host == "opencode" and (project / "opencode.jsonc").is_file():
        path = project / "opencode.jsonc"
    if not path.exists():
        return {}
    text = path.read_text("utf-8-sig")
    return json.loads(json_plain(text) if host == "opencode" else text, object_pairs_hook=unique_object)


def generated_commands(
    host: str, project: Path, home: Path, legacy: bool,
) -> dict[str, list[str]]:
    """Validate the exact isolated project commands before any CLI consumes them."""
    if host == "codex":
        cfg = tomllib.loads((project / ".codex/config.toml").read_text("utf-8-sig"))
        entries = cfg["mcp_servers"]
    elif host == "claude":
        entries = json_settings(project, host)["mcpServers"]
    else:
        entries = json_settings(project, host)["mcp"]
        entries = entries.get("servers", entries)
    if set(entries) != set(servers(legacy)):
        raise ProbeFailure(f"Unexpected {host} server configuration")
    commands: dict[str, list[str]] = {}
    for name in servers(legacy):
        settings = entries[name]
        cmd = (settings["command"] if host == "opencode"
               else [settings["command"], *settings["args"]])
        if (not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) for x in cmd)
                or not Path(cmd[0]).is_absolute() or Path(cmd[0]).stem.lower() != "uv"):
            raise ProbeFailure(f"Unexpected {host} launcher for {name}")
        if name == MAIN:
            flags = ["run", "--no-config", "--no-project", "--no-env-file", "--isolated",
                     "--python", "3.12", "--with-requirements"]
            if (not home.is_absolute() or not home.is_relative_to(project.parent / "home")
                    or cmd[1:9] != flags or len(cmd) != 18 or cmd[10] != "--with"
                    or cmd[-6:] != ["python", "-I", "-m", "alphamosaic.mcp.agent", "--home", str(home)]):
                raise ProbeFailure(f"Incorrect {host} research directory or arguments")
            wheel, lock = Path(cmd[11]), Path(cmd[9])
            if (not wheel.is_absolute() or not wheel.is_relative_to(project.parent / "home")
                    or not re.fullmatch(r"alphamosaic-[0-9.]+-py3-none-any\.whl", wheel.name)
                    or lock != wheel.parent / "requirements.txt"
                    or not all(p.is_file() and p.resolve() == p for p in (wheel, lock))):
                raise ProbeFailure(f"Unexpected {host} wheel or requirements location")
        elif cmd != [*commands[MAIN], "--profile", name.removeprefix("alphamosaic-")]:
            raise ProbeFailure(f"Different wheel, research directory or profile for {host}/{name}")
        commands[name] = cmd
    return commands


def installed_skills(
    project: Path, wheel: bytes, *, legacy: bool, compact: bool,
) -> dict[str, str]:
    """Match both project skill trees to the exact wheel before native discovery."""
    hashes = {}
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        for name in skills(legacy or compact):
            prefix = ("alphamosaic/native_skill/" if legacy
                      else f"alphamosaic/native_skills/{name}/")
            entries = [path for path in archive.namelist() if path.startswith(prefix)]
            if prefix + "SKILL.md" not in entries or len(entries) != len(set(entries)):
                raise ProbeFailure(f"Missing or duplicate skill payload: {name}")
            for entry in entries:
                relative = entry.removeprefix(prefix)
                if not re.fullmatch(r"SKILL\.md|agents/openai\.yaml|references/[a-z0-9-]+\.md", relative):
                    raise ProbeFailure(f"Unexpected skill payload: {name}")
                content = archive.read(entry)
                hashes[f"{name}/{relative}"] = hashlib.sha256(content).hexdigest()
                for directory in (".agents", ".claude"):
                    target = project / directory / "skills" / name / relative
                    if not target.is_file() or target.resolve() != target or target.read_bytes() != content:
                        raise ProbeFailure(f"Installed skill differs from the wheel: {directory}/{name}")
    return hashes


def verify_configuration(
    project: Path, home: Path, receipt: dict[str, Any], bundle: Path | None,
    *, legacy: bool = False, compact: bool = False,
) -> dict[str, Any]:
    """Match each installed command to the same isolated project and released artifacts."""
    single = legacy or compact
    expected = servers(single)
    if (receipt.get("status") != "CONNECTED" or set(receipt["hosts"]) != set(HOSTS)
            or Path(receipt["research_home"]).resolve() != home):
        raise ProbeFailure("Unexpected host or research directory in installer receipt")
    if not legacy and (set(receipt.get("servers", [])) != set(expected)
                       or set(receipt.get("skills", [])) != set(skills(single))):
        raise ProbeFailure("Installer did not register the expected skills and servers")
    commands = [generated_commands(host, project, home, single) for host in HOSTS]
    if any(profile != commands[0] for profile in commands):
        raise ProbeFailure("Generated host commands differ")
    main = commands[0][MAIN]
    wheel, lock = Path(main[11]), Path(main[9])
    wheel_bytes = wheel.read_bytes()
    lock_bytes = lock.read_bytes()
    if bundle is not None:
        with zipfile.ZipFile(bundle) as package:
            if (package.read(wheel.name) != wheel_bytes
                    or package.read("requirements.txt") != lock_bytes):
                raise ProbeFailure("Host cache and the tested bundle differ")
    return {
        "servers": list(expected), "skills": list(skills(single)), "matching_commands": True,
        "skill_sha256": installed_skills(project, wheel_bytes, legacy=legacy, compact=compact),
        "shared_home": True, "wheel_sha256": hashlib.sha256(wheel_bytes).hexdigest(),
        "requirements_sha256": hashlib.sha256(lock_bytes).hexdigest(),
    }


def discovered_skills(
    project: Path, host: str, entries: list[dict[str, Any]], legacy: bool,
) -> dict[str, str]:
    source = {"codex": "skills/list", "claude": "initialize.commands", "opencode": "debug skill"}[host]
    base = project / (".claude" if host == "claude" else ".agents") / "skills"
    seen = {}
    for name in skills(legacy):
        origin = base / name / "SKILL.md"
        # Claude exposes command names only. Check the installed file independently.
        matches = [item for item in entries if item.get("name") == name]
        if host == "codex":
            matches = [item for item in matches if item.get("enabled")
                       and Path(item["path"]).resolve() == origin]
        elif host == "opencode":
            matches = [item for item in matches if Path(item["location"]).resolve() == origin]
        if not matches or not origin.is_file() or origin.resolve() != origin:
            raise ProbeFailure(f"Missing or disabled skill {host}/{name}")
        seen[name] = source
    return seen


def checks(
    name: str, invoke: Callable[..., dict[str, Any]], restored_run: str | None = None,
) -> dict[str, Any]:
    """Exercise non-mutating tools in an isolated project. Never request market data here."""
    if name == MAIN:
        history = invoke("research_recall")
        forward = invoke("get_forward_performance")
        if (history.get("status") != "READY" or forward.get("broker_enabled") is not False
                or forward.get("signal_count") != 0):
            raise ProbeFailure("Unexpected research or forward state")
        if restored_run is not None and (
            [study["run_id"] for study in history["studies"]] != [restored_run]
            or history.get("unverified_run_ids") != []
        ):
            raise ProbeFailure("The project did not recall the migrated study")
        return {"research_recall": history["status"], "get_forward_performance": forward["status"]}
    if name == EVIDENCE:
        missing = invoke("verify_study", run_id=MISSING_RUN)
        if (missing.get("status") != "MISSING" or missing.get("run_id") != MISSING_RUN
                or missing.get("broker_enabled") is not False
                or "NO_REPORT" not in missing.get("diagnostics", [])):
            raise ProbeFailure("An unavailable study was not identified")
        tool = "archive_registry"
    else:
        tool = "research_strategies"
    registry = invoke(tool)
    if (registry.get("status") != "READY" or registry.get("broker_enabled") is not False
            or not isinstance(registry.get("strategies"), list)
            or not registry["strategies"]):
        raise ProbeFailure(f"Unavailable {name} registry")
    receipt = {tool: {"status": "READY", "count": len(registry["strategies"])}}
    if name == EVIDENCE:
        receipt["verify_study"] = {
            "run_id": MISSING_RUN, "status": "MISSING", "diagnostics": ["NO_REPORT"],
        }
        if restored_run is not None:
            found = invoke("verify_study", run_id=restored_run)
            if (found.get("run_id") != restored_run or found.get("status") != "READY"
                    or found.get("kind") != "MARKET" or found.get("study_status") != "COMPLETED"
                    or found.get("acceptance") != "REAL_DATA" or found.get("broker_enabled") is not False):
                raise ProbeFailure("Evidence service could not verify the migrated study")
            receipt["verify_study"]["restored"] = {
                key: found[key] for key in ("run_id", "status", "kind", "acceptance")
            }
        comparison = invoke("compare_studies", run_ids=[MISSING_RUN, "1" * 32])
        if (comparison.get("status") != "BLOCKED" or comparison.get("comparable") is not False
                or comparison.get("deltas") is not None
                or "UNVERIFIED_RUN" not in comparison.get("diagnostics", [])):
            raise ProbeFailure("Unavailable studies yielded an apparent comparison")
        receipt["compare_studies"] = {"status": "BLOCKED", "diagnostics": ["UNVERIFIED_RUN"]}
    else:
        plans = invoke("research_plans")
        if (plans.get("status") != "READY" or plans.get("plans") != []
                or plans.get("broker_enabled") is not False):
            raise ProbeFailure("Unexpected lab plan state")
        receipt["research_plans"] = {"status": "READY", "count": 0}
    return receipt


def stdio_calls(
    cmd: list[str], project: Path, env: dict[str, str], name: str, restored_run: str | None = None,
) -> dict[str, Any]:
    """Replay exactly one generated command through MCP, independently of a native client."""
    with launch(cmd, project, env) as process:
        channel = ControlChannel(process, "stdio")
        info = channel.request(
            "initialize", protocolVersion="2025-11-25", capabilities={},
            clientInfo={"name": "alphamosaic_project_probe", "version": "1"},
        )
        catalog = channel.request("tools/list")
        if catalog.get("nextCursor"):
            raise ProbeFailure(f"Unexpected pagination in small {name} catalog")
        result = inventory(name, [tool["name"] for tool in catalog["tools"]])
        result["protocol"] = info["protocolVersion"]

        def invoke(tool: str, **arguments: Any) -> dict[str, Any]:
            reply = channel.request("tools/call", name=tool, arguments=arguments)
            return structured(reply, name, tool)

        result["calls"] = checks(name, invoke, restored_run)
        if restored_run is not None and name == MAIN:
            result["recalled_run_id"] = restored_run
    if process.returncode:
        raise ProbeFailure(f"{name} stdio check did not exit normally")
    return result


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
    summary["bundle"] = folder.relative_to(home).as_posix()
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


def codex_catalog(channel: ControlChannel, tid: str, name: str) -> dict[str, Any]:
    response = channel.request("mcpServerStatus/list", serverName=name, threadId=tid)
    matches = [row for row in response["data"] if row["name"] == name]
    if len(matches) != 1:
        raise ProbeFailure(f"Missing or duplicate Codex server {name}")
    return inventory(name, list(matches[0]["tools"]))


def codex(
    channel: ControlChannel, project: Path, report: dict[str, Any], live_home: Path | None,
    legacy: bool, restored_run: str | None = None,
) -> None:
    info = channel.request(
        "initialize", clientInfo={"name": "alphamosaic_probe", "version": "1"},
        capabilities={"experimentalApi": True},
    )
    if Path(info["codexHome"]).resolve() != project.parent / "home/.codex":
        raise ProbeFailure("Codex did not honor the isolated home")
    roots = channel.request("skills/list", cwds=[str(project)], forceReload=True)
    entries = [item for group in roots["data"] for item in group["skills"]]
    report["skills"] = discovered_skills(project, "codex", entries, legacy)
    thread = channel.request("thread/start", cwd=str(project), ephemeral=True, sandbox="read-only")
    tid = thread["thread"]["id"]
    for name in servers(legacy):
        details = codex_catalog(channel, tid, name)

        def invoke(tool: str, *, server: str = name, **arguments: Any) -> dict[str, Any]:
            payload = call(channel, tid, tool, server=server, **arguments)
            if tool == "research_recall" and restored_run is None and payload.get("studies") != []:
                raise ProbeFailure("Expected empty study history in the new project")
            return payload

        details["calls"] = checks(name, invoke, restored_run)
        if restored_run is not None and name == MAIN:
            details["recalled_run_id"] = restored_run
        report["servers"][name] = details
    report["calls"] = report["servers"][MAIN]["calls"]
    report["native_execution"] = "mcpServer/tool/call"
    report["broker_enabled"] = False
    if live_home is not None:
        report["live"] = {"status": "FAILED"}
        live_study(channel, tid, live_home, report["live"])


def claude(
    channel: ControlChannel, project: Path, report: dict[str, Any], legacy: bool,
) -> None:
    init = channel.request("initialize")
    report["skills"] = discovered_skills(project, "claude", init["commands"], legacy)
    while True:
        rows = channel.request("mcp_status")["mcpServers"]
        current = {}
        for name in servers(legacy):
            matches = [s for s in rows if s["name"] == name]
            if len(matches) > 1:
                raise ProbeFailure(f"Duplicate Claude MCP service {name}")
            if not matches:
                continue
            server = matches[0]
            if server["status"] == "connected":
                current[name] = inventory(name, [t["name"] for t in server["tools"]])
            elif server["status"] in {"disabled", "failed", "needs-auth"}:
                raise ProbeFailure(f"Claude SDK could not connect to {name}")
        if set(current) == set(servers(legacy)):
            report["servers"] = current
            return
        time.sleep(0.5)


def opencode_servers(listing: str, legacy: bool) -> dict[str, Any]:
    plain = re.sub(r"\x1b\[[0-9;]*m", "", listing)
    results = {}
    for name in servers(legacy):
        pattern = rf"(?<![\w-]){re.escape(name)}[ \t]+connected\b"
        if len(re.findall(pattern, plain, flags=re.I)) != 1:
            raise ProbeFailure(f"OpenCode did not report one active {name} server")
        results[name] = {"status": "CONNECTED", "tool_names": "NOT_EXPOSED_BY_MCP_LIST"}
    return results


def probe(
    host: str, project: Path, env: dict[str, str], live_home: Path | None, *,
    home: Path, legacy: bool = False, restored_run: str | None = None,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "status": "NOT_RUN",
        "skill": None,
        "mcp": "NOT_VERIFIED",
        "calls": {},
        "skills": {},
        "servers": {},
        "native_execution": "NOT_RUN",
        "automatic_skill_choice": "NOT_VERIFIED",
        "model_turns": "NOT_RUN",
    }
    binary = shutil.which(host)
    if not binary:
        return {**report, "reason": "CLI not installed"}
    try:
        commands = generated_commands(host, project, home, legacy)
        version = run([binary, "--version"], project, env)
        match = re.search(r"\d+\.\d+\.\d+", version)
        report["version"] = match.group() if match else None
        if host == "opencode":
            entries = json.loads(run([binary, "debug", "skill"], project, env, 120))
            report["skills"] = discovered_skills(project, host, entries, legacy)
            listing = run([binary, "mcp", "list"], project, env, 150)
            report["servers"] = opencode_servers(listing, legacy)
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
                    codex(channel, project, report, live_home, legacy, restored_run)
                else:
                    claude(channel, project, report, legacy)
            if process.returncode:
                raise ProbeFailure("Native control channel exited abnormally")
        report["skill"] = report["skills"][MAIN]
        report["mcp"] = "CONNECTED"
        if host != "opencode":
            report["tool_count"] = report["servers"][MAIN]["tool_count"]
            report["total_tools"] = sum(x["tool_count"] for x in report["servers"].values())
        if host != "codex":
            # These are separate MCP clients, never simulated native tool calls.
            report["project_stdio"] = {}
            for name, command in commands.items():
                report["project_stdio"][name] = stdio_calls(command, project, env, name, restored_run)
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy", action="store_true", help="Verify a 0.7 single-server bundle")
    mode.add_argument("--compact", action="store_true", help="Verify a 0.8 compact installation")
    parser.add_argument("--output", type=Path, help="Fresh private lab outside existing projects")
    parser.add_argument("--offline", action="store_true", help="Use the existing uv cache")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use Codex MCP to research AAPL MSFT JPM with public short history",
    )
    args = parser.parse_args()
    installer = args.bundle.resolve() if args.bundle else ROOT / "install.py"
    if not installer.is_file() or (args.bundle and installer.suffix != ".pyz"):
        parser.error("Expected an existing installer or .pyz release bundle")
    lab = args.output.resolve() if args.output else ROOT / "runtime/host-lab" / uuid4().hex[:12]
    project = lab / "project"
    lab.mkdir(parents=True, exist_ok=False)
    project.mkdir()
    env = isolated_environment(lab / "home")
    result: dict[str, Any] = {
        "started": datetime.now(UTC).isoformat(),
        "lab": lab.relative_to(ROOT).as_posix() if lab.is_relative_to(ROOT) else "PRIVATE_OUTPUT",
        "installer": installer.name,
        "sha256": hashlib.sha256(installer.read_bytes()).hexdigest(),
        "model_turns": "NOT_RUN",
        "scope": "Native discovery, explicit Codex calls, and independent project stdio checks",
        "legacy": args.legacy,
        "compact": args.compact,
        "automatic_skill_choice": "NOT_VERIFIED",
        "hosts": {},
        "installation": "NOT_RUN",
        "status": "FAILED",
        "live_requested": args.live,
    }
    try:
        if args.offline:
            env.update(UV_OFFLINE="1", UV_LINK_MODE="hardlink",
                       UV_CACHE_DIR=subprocess.check_output(["uv", "--no-config", "cache", "dir"], text=True).strip(),
                       UV_PYTHON_INSTALL_DIR=subprocess.check_output(["uv", "--no-config", "python", "dir"], text=True).strip())
        uv = ["uv", "run", "--no-project"]
        uv += ["--python", "3.12", "python"] if args.bundle else ["--script"]
        command = [*uv, str(installer), "--host", "all", "--project", str(project)]
        if args.compact:
            command.append("--compact")
        setup = run(command, project, env, 360)
        receipt = json.loads(setup)
        home = Path(receipt["research_home"]).resolve()
        result["configuration"] = verify_configuration(
            project, home, receipt, args.bundle, legacy=args.legacy, compact=args.compact,
        )
        result["installation"] = "PASS"
        configure_hosts(project, env, args.live)
        live_home = home if args.live else None
        for host in HOSTS:
            result["hosts"][host] = probe(
                host, project, env, live_home, home=home, legacy=args.legacy or args.compact,
            )
        result["status"] = (
            "PASS" if all(r["status"] == "PASS" for r in result["hosts"].values()) else "PARTIAL"
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ProbeFailure,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
    ) as exc:
        result["reason"] = str(exc) if isinstance(exc, ProbeFailure) else type(exc).__name__
    result["finished"] = datetime.now(UTC).isoformat()
    output = json.dumps(result, ensure_ascii=False, indent=2)
    (lab / "result.json").write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    if not __package__:
        # Direct script execution puts scripts/ on the import path, not its parent.
        sys.path.insert(0, str(ROOT))
    sys.exit(main())
