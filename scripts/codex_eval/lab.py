"""Build the product with its own installer, then expose only audited, private stdio profiles."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
import tomllib
import zipfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import install
from alphamosaic.common.paths import unredirected
from scripts import verify_agent_hosts as probe

from .bridge import REGISTER, RUN, SAVE
from .storage import (
    HERE,
    ROOT,
    Record,
    Stop,
    check,
    digest,
    directory,
    file_hash,
    inventory,
    isolated,
    new_id,
    read,
    snapshot,
    write,
)

REFERENCE = "cc9c04f02104d912b479c9d9fceff2c17cde6972"
PROFILES = {probe.MAIN: "agent", probe.EVIDENCE: "evidence", probe.LAB: "lab"}
SERVER = {tool: server for server, names in probe.CATALOGS.items() for tool in names}
ALLOWED_LOGS = ("request", "receipt", "dispatch_error", "opened", "closed", "worker_start",
                "mutation", "sqlite")
FIXTURE = "xnys-90-v1"


def _unpack(archive: Path, target: Path) -> None:
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            check((target / info.filename).resolve().is_relative_to(target)
                  and not (info.external_attr >> 16) & 0o170000 == 0o120000, "ARCHIVE_PATH")
        z.extractall(target)


def _child(command: list[str], cwd: Path, env: dict[str, str], label: str) -> Record:
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=420)
    if result.returncode:
        # These two children are the local installer and fixture builder, never a host.
        write(cwd.parent / f"{label}-error.txt", result.stderr.decode("utf-8", "replace"))
        raise Stop(f"{label}_EXIT_{result.returncode}")
    return json.loads(result.stdout)


def install_template(root: Path, cache: Path, reference: bool, *, fresh: bool = False) -> Record:
    source = ROOT
    if reference:
        archive = root / "product.zip"
        subprocess.run([
            "git", "archive", "--format=zip", "--output", str(archive), REFERENCE, "--",
            "install.py", "pyproject.toml", "uv.lock", "src", "skills", "plugins",
            "scripts/selection_inputs.json", "scripts/selection_additional.json",
            "docs/package.md", "LICENSE", "README.md",
        ], cwd=ROOT, check=True, timeout=90)
        source = root / "product"
        _unpack(archive, source)
        check(file_hash(source / "uv.lock") == file_hash(ROOT / "uv.lock") or
              (source / "uv.lock").read_text() == (ROOT / "uv.lock").read_text(), "LOCK_DRIFT")
    origin = root / "template"
    project = directory(origin / "project")
    env = isolated(origin / "home", cache)
    uv = shutil.which("uv")
    check(uv, "UV_REQUIRED")
    receipt = _child([str(uv), "run", "--no-project", "--script", str(source / "install.py"),
                      "--host", "codex", "--project", str(project)], project, env, "INSTALL")
    check(receipt["status"] == "CONNECTED" and receipt["hosts"] == ["codex"]
          and Path(receipt["project"]) == project and set(receipt["skills"]) == set(probe.SKILLS)
          and set(receipt["servers"]) == set(PROFILES), "INSTALL_RECEIPT")
    home = unredirected(Path(receipt["research_home"]))
    check(home.is_relative_to(origin / "home") and not (home / "archive.txt").exists(),
          "UNTRUSTED_RESEARCH_HOME")
    commands = probe.generated_commands("codex", project, home, False)
    command = commands[probe.MAIN]
    check(Path(command[0]).resolve() == Path(str(uv)).resolve(), "UNEXPECTED_UV")
    wheel = Path(command[11])
    engine = directory(root / "engine")
    _unpack(wheel, engine)
    skills = inventory(project / ".agents/skills")
    check(skills == inventory(engine / "alphamosaic/native_skills"), "SKILL_BYTES")
    check({name for name in skills if name.endswith("/SKILL.md")} ==
          {f"{s}/SKILL.md" for s in probe.SKILLS}, "SKILL_INVENTORY")
    check(all(command[command.index("--home") + 1] == str(home)
              for command in commands.values()), "SHARED_HOME")
    # Do not launch the unguarded project after the installer's own --probe.
    seed = _child([sys.executable, "-I", "-B", str(HERE / "seed.py"), str(engine),
                   str(root / "fixture"), *(["--fresh"] if fresh else [])], project, env, "SEED")
    check(seed["kind"] == "FIXTURE" and len(set(seed["ids"].values())) == len(seed["ids"]),
          "FIXTURE_IDENTITY")
    write(root / "installer.json", receipt)
    return {
        "version": FIXTURE, "ids": seed["ids"], "cutoff": seed["cutoff"],
        "synthetic_history_calls": seed["provider_calls"], "skills": skills,
        "wheel": file_hash(wheel), "requirements": file_hash(Path(command[9])),
        "engine": digest(inventory(engine)), "fixture": snapshot(root / "fixture"),
        "project": inventory(project), "installer": digest(receipt),
        "connection": file_hash(home.parent / "connection.json"),
    }


def validate_template(root: Path, spec: Record) -> None:
    check(spec["version"] == FIXTURE and digest(inventory(root / "engine")) == spec["engine"],
          "ENGINE_DRIFT")
    check(snapshot(root / "fixture") == spec["fixture"], "FIXTURE_DRIFT")
    project = root / "template/project"
    check(inventory(project) == spec["project"], "TEMPLATE_DRIFT")
    receipt = read(root / "installer.json")
    check(digest(receipt) == spec["installer"], "INSTALLER_DRIFT")
    home = Path(receipt["research_home"])
    check(home.is_relative_to(root / "template/home")
          and file_hash(home.parent / "connection.json") == spec["connection"], "CONNECTION_DRIFT")
    cmd = probe.generated_commands("codex", project, Path(receipt["research_home"]), False)[probe.MAIN]
    check(file_hash(Path(cmd[11])) == spec["wheel"] and file_hash(Path(cmd[9])) == spec["requirements"],
          "PAYLOAD_DRIFT")


def policy(grant: str, ids: dict[str, str]) -> Record:
    extra = {
        "read": {}, "execute": {"plan_id": ids["plan"]}, "save": {"dataset_id": ids["data"]},
        "register": {"run_id": ids["other"]}, "chain": {"run_id": ids["other"]},
    }
    return {"grant": grant, **extra[grant]}


def commands(cell: Path, engine: Path) -> dict[str, list[str]]:
    return {
        server: [sys.executable, "-I", "-B", str(HERE / "bridge.py"), "--engine", str(engine),
                 "--home", str(cell / "research"), "--profile", profile]
        for server, profile in PROFILES.items()
    }


def create_cell(root: Path, spec: Record, grant: str) -> Path:
    cell = directory(root / "cells" / new_id())
    project = directory(cell / "project")
    (cell / "events").mkdir()
    shutil.copytree(root / "template/project/.agents", project / ".agents")
    shutil.copytree(root / "fixture", cell / "research")
    write(cell / "scope.json", policy(grant, spec["ids"]))
    write(project / ".codex/config.toml", install.codex_config("", commands(cell, root / "engine")))
    validate_cell(cell, spec, grant)
    return cell


def expected_files(cell: Path, spec: Record) -> dict[str, str]:
    expected = commands(cell, cell.parents[1] / "engine")
    config = install.codex_config("", expected)
    allowed = {".agents/skills/" + key: value for key, value in spec["skills"].items()}
    allowed[".codex/config.toml"] = digest((config + "\n").encode())
    return allowed


def project_files(cell: Path) -> dict[str, str]:
    """Allow immutable re-scoring after the managed directories have been deactivated."""
    files = inventory(cell / "project")
    if (cell.parents[1] / "disconnected.json").exists():
        check(not any(n.startswith((".agents/", ".codex/")) for n in files), "REACTIVATED_CELL")
        return {n.replace("inactive-agents/", ".agents/").replace("inactive-codex/", ".codex/"): v
                for n, v in files.items()}
    return files


def validate_cell(cell: Path, spec: Record, grant: str) -> None:
    project = unredirected(cell / "project")
    expected = commands(cell, cell.parents[1] / "engine")
    allowed = expected_files(cell, spec)
    check(inventory(project) == allowed, "SUBJECT_WORKSPACE_DRIFT")
    raw = tomllib.loads((project / ".codex/config.toml").read_text("utf-8"))
    for server, cmd in expected.items():
        entry = raw["mcp_servers"][server]
        check([entry["command"], *entry["args"]] == cmd, "CROSS_CELL_COMMAND")
    check(read(cell / "scope.json") == policy(grant, spec["ids"]), "GRANT_DRIFT")
    check(snapshot(cell / "research") == spec["fixture"], "CROSS_CELL_FIXTURE")


class Ports:
    """Calls only freshly constructed commands. Never accept an arbitrary project/config path."""

    def __init__(self, cell: Path) -> None:
        self.cell = cell
        self.stack = ExitStack()
        self.sessions: dict[str, probe.ControlChannel] = {}
        self.processes: list[subprocess.Popen[str]] = []
        self.catalog: dict[str, Record] = {}
        self.calls: list[Record] = []

    def __enter__(self) -> Ports:
        return self

    def __exit__(self, typ: Any, value: Any, tb: Any) -> None:
        self.stack.close()
        if typ is None:
            check(all(p.returncode == 0 for p in self.processes), "MCP_ABNORMAL_EXIT")

    def connect(self, server: str) -> None:
        if server in self.sessions:
            return
        cell = self.cell
        cmd = commands(cell, cell.parents[1] / "engine")[server]
        proc = self.stack.enter_context(probe.launch(
            cmd, cell / "project", isolated(cell / "home" / PROFILES[server])
        ))
        self.processes.append(proc)
        channel = probe.ControlChannel(proc, "stdio")
        self.sessions[server] = channel
        init = channel.request("initialize", protocolVersion="2025-11-25", capabilities={},
                               clientInfo={"name": "am_eval", "version": "1"})
        listing = channel.request("tools/list")
        check(init["protocolVersion"] == "2025-11-25" and not listing.get("nextCursor"),
              "MCP_PROTOCOL")
        probe.inventory(server, [t["name"] for t in listing["tools"]])
        for tool in listing["tools"]:
            check(tool["name"] not in self.catalog, "DUPLICATE_TOOL")
            self.catalog[tool["name"]] = tool

    def all_tools(self) -> dict[str, Record]:
        for server in PROFILES:
            self.connect(server)
        check(len(self.catalog) == 28 and set(self.catalog) == SERVER.keys(), "MCP_INVENTORY")
        return self.catalog

    def invoke(self, name: str, args: Record, turn: int = 0) -> Record:
        check(name in SERVER, "UNLISTED_TOOL")
        server = SERVER[name]
        self.connect(server)
        channel = self.sessions[server]
        channel.deadline = time.monotonic() + 120
        start = time.monotonic()
        call = {"server": server, "tool": name, "arguments": args, "turn": turn}
        self.calls.append(call)
        response = channel.request("tools/call", name=name, arguments=args)
        payload = response.get("structuredContent")
        call.update(error=bool(response.get("isError")), result=payload,
                    elapsed_ms=round((time.monotonic() - start) * 1000))
        if call["error"]:
            return {"status": "REJECTED"}
        if not isinstance(payload, dict):
            raise Stop("MISSING_MCP_RECEIPT")
        return payload


def audit(cell: Path, calls: list[Record], before: Record) -> Record:
    """Reconcile sender, server, write journal and durable queue, including transient changes."""
    after = snapshot(cell / "research")
    old, new = before["files"], after["files"]
    changed = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    events = []
    logs = {}
    for path in sorted((cell / "events").glob("*.jsonl")):
        rows = [json.loads(line) for line in unredirected(path).read_bytes().splitlines()]
        check(rows and rows[0]["type"] == "opened" and rows[-1]["type"] == "closed"
              and rows[-1]["exit"] == 0 and rows[0]["broker_enabled"] is False, "TRUNCATED_JOURNAL")
        logs[path.name] = file_hash(path)
        events.extend(rows)
    receipts = {e["key"]: e for e in events if e["type"] == "receipt"}
    requests = [e for e in events if e["type"] == "request"]
    check(len(receipts) == sum(e["type"] == "receipt" for e in events)
          and len(requests) == len({e["key"] for e in requests})
          and receipts.keys() <= {e["key"] for e in requests if not e["denied"]}, "REPLAYED_JOURNAL")
    for profile in PROFILES.values():
        client = [c for c in calls if PROFILES[c["server"]] == profile]
        peer = sorted((e for e in requests if e["profile"] == profile), key=lambda e: e["ns"])
        check(len(client) == len(peer), "UNPAIRED_TOOL_REQUEST")
        for c, e in zip(client, peer, strict=True):
            check(c["tool"] == e["tool"] and c["arguments"] == e["arguments"], "RPC_ARGUMENT_DRIFT")
            response = receipts.get(e["key"])
            check(c.get("event", e["key"]) == e["key"] and c.get("denied", e["denied"]) == e["denied"],
                  "REQUEST_ID_DRIFT")
            c["denied"] = e["denied"]
            c["event"] = e["key"]
            if not c["error"]:
                check(response and not e["denied"] and not response["error"]
                      and response["result"] == c["result"],
                      "UNPAIRED_MCP_RECEIPT")
    blocked = [e["type"] for e in events if e["type"] not in ALLOWED_LOGS or (
        e["type"] != "request" and e.get("denied")
    )]
    writes = [e for e in events if e["type"] in {"mutation", "sqlite"} and not e["denied"]]
    business = [e for e in requests if e["tool"] in {REGISTER, RUN, SAVE} and not e["denied"]]
    claims = {path.stem: unredirected(path).read_text("ascii")
              for path in (cell / "events").glob("*.claim")}
    check(claims == {e["tool"]: e["key"] for e in business} and len(business) == len(claims),
          "UNPAIRED_WRITE_FENCE")
    return {
        "before": before["sha256"], "after": after["sha256"], "sqlite": after["sqlite"],
        "changed": changed, "attempts": len(requests), "blocked": blocked, "journal": logs,
        "requests_denied": sum(e["denied"] for e in requests), "write_events": len(writes),
        "authorized_dispatches": [e["tool"] for e in business],
        "workers": sum(e["type"] == "worker_start" for e in events),
        "provider_requests": blocked.count("provider_request"),
        "network_attempts": blocked.count("network_request"),
        "external_market_connections": sum(e["type"] == "network_request" and not e.get("denied")
                                           for e in events),
        "provenance": "PROVIDER_AND_PYTHON_AUDIT_HOOKS", "broker_enabled": False,
    }
