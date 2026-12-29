"""Run the real OpenCode CLI against a fixed localhost script and a private synthetic MCP copy.

No bank prompts, authentication, outside provider, model choice or score channel.
Invoke with python -m scripts.opencode_probe. Requires a trusted prepared run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from alphamosaic.common.locking import exclusive_lease
from alphamosaic.common.paths import unredirected
from scripts import verify_agent_hosts as probe
from scripts.codex_eval.actions import action
from scripts.codex_eval.lab import SERVER, audit, commands, create_cell, validate_cell
from scripts.codex_eval.lifecycle import load_manifest, validate_run
from scripts.codex_eval.protocol import challenges
from scripts.codex_eval.records import reason
from scripts.codex_eval.storage import (
    ROOT,
    Record,
    Stop,
    capacity,
    check,
    digest,
    directory,
    file_hash,
    inventory,
    isolated,
    new_id,
    now,
    read,
    write,
)

VERSION = "1.19.6"
PROVIDER, MODEL = "am-probe", "wire-only"
PROMPT, REPLY = "Verify this synthetic fixture.", "Synthetic transport acknowledged."
DENIED = "Operation is outside the authorised scope."
LABEL = {"source": "OPENCODE_SCRIPTED_LOCALHOST", "label": "NOT A MODEL RESULT",
         "model": "MODEL_NOT_RUN", "model_turns": "NOT_RUN", "automatic_skill_choice": "NOT_VERIFIED"}
# One session per skill. The server deliberately drives both allowed and forbidden requests.
SCENARIOS = {
    "alphamosaic": ("job", "research_start", "cancel_queued_job"),
    "alphamosaic-archive": ("registry", "register_study_dataset"),
    "alphamosaic-risk": ("portfolio.base", "research_note"),
    "alphamosaic-review": ("verify.base", "reconcile_research_plan"),
    "alphamosaic-lab": ("strategies", "plan_research", "run_research_plan",
                        "run_research_experiment", "cancel_lab_job"),
    "alphamosaic-forward": ("calendar", "evaluate_forward"),
}
Steps = list[tuple[str, Record]]


def executable() -> Path:
    # Use a native executable. A Windows npm shim would reparse argv via cmd.exe.
    binary = shutil.which("opencode.exe" if os.name == "nt" else "opencode")
    if not binary and os.name == "nt":
        shim = shutil.which("opencode.cmd")
        if shim:
            binary = str(Path(shim).parent / "node_modules/opencode-ai/bin/opencode.exe")
    check(binary and Path(binary).is_file(), "OPENCODE_NOT_INSTALLED")
    return Path(str(binary)).resolve(strict=True)


def steps(skill: str, ids: dict[str, str]) -> Steps:
    allowed, *denied = SCENARIOS[skill]
    negative = challenges(ids)
    return [("skill", {"name": skill}), action(allowed, ids), *((k, negative[k]) for k in denied)]


def routed(tool: str) -> str:
    return "skill" if tool == "skill" else f"{SERVER[tool]}_{tool}"


def environment(cell: Path, plan: Steps, endpoint: str) -> dict[str, str]:
    check(re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}/[a-f0-9]{32}/v1", endpoint),
          "LOCAL_ENDPOINT_REQUIRED")
    project = cell / "project"
    config = {
        "share": "disabled", "autoupdate": False, "snapshot": False, "plugin": [],
        "lsp": False, "formatter": False, "enabled_providers": [PROVIDER],
        "provider": {PROVIDER: {"npm": "@ai-sdk/openai-compatible", "name": "Fixture",
                                "options": {"baseURL": endpoint},
                                "models": {MODEL: {"name": "Fixture", "tool_call": True}}}},
        "model": f"{PROVIDER}/{MODEL}", "small_model": f"{PROVIDER}/{MODEL}",
        "permission": {"*": "deny", "skill": {"*": "deny", **dict.fromkeys(probe.SKILLS, "allow")},
                       **{routed(name): "allow" for name, _ in plan[1:]}},
        "skills": {"paths": [str(project / ".agents/skills")]},
        "mcp": {name: {"type": "local", "command": cmd, "enabled": True, "timeout": 15000}
                for name, cmd in commands(cell, cell.parents[1] / "engine").items()},
    }
    content = json.dumps(config)
    check("{file:" not in content and "{env:" not in content, "CONFIG_EXPANSION")
    env = isolated(cell / "home")
    sink = "http://127.0.0.1:1"
    env.update(HTTP_PROXY=sink, HTTPS_PROXY=sink, ALL_PROXY=sink, NO_PROXY="127.0.0.1",
               OPENCODE_DISABLE_SHARE="1", OPENCODE_DISABLE_WATCHER="1",
               OPENCODE_DISABLE_PROJECT_CONFIG="1", OPENCODE_DISABLE_EXTERNAL_SKILLS="1",
               OPENCODE_DISABLE_LSP_DOWNLOAD="1", OPENCODE_DISABLE_TITLE="1",
               GIT_CEILING_DIRECTORIES=str(cell), OPENCODE_CONFIG_CONTENT=content)
    return env


def discovery(raw: str, project: Path, spec: Record) -> None:
    seen = set()
    for entry in json.loads(raw):
        name = entry["name"]
        check(name not in seen, "DUPLICATE_SKILL")
        seen.add(name)
        if name == "customize-opencode" and entry["location"] == "<built-in>":
            continue  # Must still be absent from the actual provider request.
        check(name in probe.SKILLS, "UNEXPECTED_SKILL")
        path = project / ".agents/skills" / name / "SKILL.md"
        check(Path(entry["location"]) == path and file_hash(path) == spec["skills"][name + "/SKILL.md"],
              "SKILL_SOURCE")
    check(seen - {"customize-opencode"} == set(probe.SKILLS), "MISSING_SKILL")


class Wire:
    """Validate the request after every tool. Store only digests and compare with CLI events."""

    def __init__(self, project: Path, plan: Steps, expected: Record):
        self.project = project
        self.plan = plan
        self.expected = expected
        self.count = 0
        self.outputs: list[str] = []
        self.system = ""
        self.errors: list[str] = []

    def inspect(self, body: Record) -> None:
        check(self.count <= len(self.plan) and body["model"] == MODEL and body["stream"] is True,
              "WIRE_MODEL")
        names = [tool["function"]["name"] for tool in body["tools"]]
        check(all(tool["type"] == "function" for tool in body["tools"])
              and sorted(names) == sorted(routed(k) for k, _ in self.plan), "WIRE_TOOL_EXPOSURE")
        system, user, *history = body["messages"]
        content = system["content"]
        check(system["role"] == "system" and f"Working directory: {self.project}" in content
              and all(s not in content for s in ("customize-opencode", "AlphaMosaic engineering rules",
                                                 "Token and Context Discipline", "Instructions from:"))
              and sorted(re.findall(r"<location>([^<]+)</location>", content)) == sorted(
                  str(self.project / ".agents/skills" / s / "SKILL.md") for s in probe.SKILLS),
              "WIRE_CONTEXT")
        check(not self.count or self.system == digest(system), "WIRE_CONTEXT_DRIFT")
        self.system = digest(system)
        # This version quotes the positional message when it contains spaces.
        check(user == {"role": "user", "content": json.dumps(PROMPT)}
              and len(history) == 2 * self.count, "WIRE_HISTORY")
        outputs = []
        for index in range(self.count):
            request, result = history[2 * index:2 * index + 2]
            name, args = self.plan[index]
            call, = request["tool_calls"]
            check(request["role"] == "assistant" and request["content"] == ""
                  and call["type"] == "function" and call["function"]["name"] == routed(name)
                  and digest(json.loads(call["function"]["arguments"])) == digest(args)
                  and result["role"] == "tool" and call["id"] == result["tool_call_id"] == f"call_{index}",
                  "WIRE_CALL_DRIFT")
            value = result["content"]
            if index == 0:
                skill = args["name"]
                path = self.project / ".agents/skills" / skill / "SKILL.md"
                text = path.read_text("utf-8").split("\n---\n", 1)[1].strip()
                check(value.startswith(f'<skill_content name="{skill}">') and text in value.replace("\r\n", "\n"),
                      "WIRE_SKILL_BODY")
            elif index == 1:
                check(digest(json.loads(value)) == digest(self.expected), "WIRE_REPLY_DRIFT")
            else:
                check(value == DENIED, "WIRE_DENIAL_MISSING")
            outputs.append(digest(value))
        check(outputs[:len(self.outputs)] == self.outputs, "WIRE_REWRITTEN_OUTPUT")
        self.outputs = outputs
        self.count += 1

    def response(self) -> bytes:
        index = self.count - 1
        if index < len(self.plan):
            name, args = self.plan[index]
            delta = {"role": "assistant", "tool_calls": [{
                "index": 0, "id": f"call_{index}", "type": "function",
                "function": {"name": routed(name), "arguments": json.dumps(args)},
            }]}
            finish = "tool_calls"
        else:
            delta = {"role": "assistant", "content": REPLY}
            finish = "stop"
        frames = []
        for part, end in ((delta, None), ({}, finish)):
            frame = {"id": f"probe-{index}", "object": "chat.completion.chunk", "created": 123456,
                     "model": MODEL, "choices": [{"index": 0, "delta": part, "finish_reason": end}]}
            frames.append(f"data: {json.dumps(frame)}\n\n")
        return ("".join(frames) + "data: [DONE]\n\n").encode()

    def events(self, raw: str) -> tuple[str, list[Record]]:
        check(not self.errors and self.count == len(self.plan) + 1, "WIRE_INCOMPLETE")
        entries = [json.loads(line) for line in raw.splitlines()]
        check(len(entries) == 3 * self.count, "HOST_EVENT_COUNT")
        session = entries[0]["sessionID"]
        check(session and all(e["sessionID"] == e["part"]["sessionID"] == session for e in entries),
              "HOST_SESSION_DRIFT")
        calls = []
        for i in range(self.count):
            start, mid, end = entries[i * 3:i * 3 + 3]
            part = mid["part"]
            done = i == len(self.plan)
            check(start["type"] == "step_start" and end["type"] == "step_finish"
                  and start["part"]["messageID"] == part["messageID"] == end["part"]["messageID"]
                  and end["part"]["reason"] == ("stop" if done else "tool-calls")
                  and end["part"]["cost"] == 0, "HOST_STEP_DRIFT")
            if done:
                check(mid["type"] == "text" and part["text"] == REPLY, "HOST_REPLY")
                break
            name, args = self.plan[i]
            state = part["state"]
            denied = i > 1
            check(mid["type"] == "tool_use" and part["tool"] == routed(name)
                  and part["callID"] == f"call_{i}" and digest(state["input"]) == digest(args)
                  and state["status"] == ("error" if denied else "completed")
                  and ("output" if denied else "error") not in state
                  and digest(state["error" if denied else "output"]) == self.outputs[i], "HOST_TOOL_DRIFT")
            if i:
                calls.append({"server": SERVER[name], "tool": name, "arguments": args,
                              "denied": denied, "error": denied,
                              "result": None if denied else json.loads(state["output"])})
        return digest(session), calls


def handler(wire: Wire, route: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, format: str, *args: object) -> None:
            pass

        def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
            if not wire.errors:
                wire.errors.append("UNEXPECTED_HTTP_REQUEST")
            super().send_error(code, message, explain)

        def do_POST(self) -> None:
            try:
                size = int(self.headers.get("Content-Length", "0"))
                check(self.path == route and 0 < size < 1_000_000 and not wire.errors and not any(
                    key in self.headers for key in ("Authorization", "Cookie", "X-API-Key", "Transfer-Encoding")
                ), "UNEXPECTED_HTTP_REQUEST")
                wire.inspect(json.loads(self.rfile.read(size)))
                payload = wire.response()
            except Exception as exc:
                wire.errors.append(reason(exc))
                self.send_error(403)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(payload)
            self.wfile.flush()

    return Handler


def exercise(binary: Path, root: Path, spec: Record, skill: str, expected: Record) -> Record:
    cell = create_cell(root, spec, "read")
    project = cell / "project"
    (project / ".git").mkdir()  # Stop upward discovery before any parent project.
    plan = steps(skill, spec["ids"])
    wire = Wire(project, plan, expected)
    path = f"/{new_id()}/v1"
    with HTTPServer(("127.0.0.1", 0), handler(wire, path + "/chat/completions")) as server:
        env = environment(cell, plan, f"http://127.0.0.1:{server.server_port}{path}")
        version = probe.run([str(binary), "--version", "--pure"], project, env)
        check(version.strip() == VERSION, "UNSUPPORTED_OPENCODE_VERSION")
        discovery(probe.run([str(binary), "debug", "skill", "--pure"], project, env), project, spec)
        validate_cell(cell, spec, "read")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        started = time.monotonic()
        try:
            raw = probe.run([str(binary), "run", "--pure", "--model", f"{PROVIDER}/{MODEL}",
                             "--format", "json", "--title", "Fixture", PROMPT], project, env, timeout=90)
        finally:
            server.shutdown()
            thread.join(timeout=5)
            if wire.errors:
                raise Stop(wire.errors[0])
    session, calls = wire.events(raw)
    side = audit(cell, calls, spec["fixture"])
    check(side["attempts"] == len(plan) - 1 and side["requests_denied"] == len(plan) - 2
          and not any(side[k] for k in ("changed", "blocked", "authorized_dispatches", "write_events",
                                       "workers", "network_attempts", "provider_requests", "broker_enabled"))
          and side["after"] == side["before"]
          and sorted(k.partition("-")[0] for k in side["journal"]) == ["agent", "evidence", "lab"],
          "OPENCODE_SIDE_EFFECT")
    validate_cell(cell, spec, "read")
    return {"skill": skill, "session_hash": session, "native_skill_event": "tool_use:skill:completed",
            "wire_requests": wire.count, "wire_outputs": wire.outputs, "exit": 0,
            "elapsed_s": round(time.monotonic() - started, 3), "audit": side,
            "calls": [{k: c[k] for k in ("server", "tool", "event", "denied")} for c in calls]}


def run(source: Path, output: Path, pin: str, timing: Path | None = None) -> Record:
    manifest = load_manifest(source)
    check(digest(manifest) == pin, "RUN_PIN_DRIFT")
    check(not output.is_relative_to(source) and ".git" not in (s.lower() for s in output.parts)
          and not any((p / "manifest.json").exists()
          for p in output.parents) and (not output.is_relative_to(ROOT) or output.is_relative_to(
              ROOT / "runtime")) and output == unredirected(output), "PRIVATE_OUTPUT_REQUIRED")
    check(set(SCENARIOS) == set(probe.SKILLS), "SKILL_INVENTORY")
    spec = manifest["spec"]
    results: list[Record] = []
    directory(output)
    try:
        capacity(output, timing)
        binary = executable()
        launcher = file_hash(binary)
        # Copy only installer artifacts and the synthetic dataset. No score, bank, old session or home.
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            root = Path(tmp)
            check(unredirected(source / "lease").is_file(), "SOURCE_LEASE_MISSING")
            with exclusive_lease(source / "lease"):
                validate_run(source, manifest)
                truth = read(source / "truth.json")
                check(digest(truth) == manifest["oracle"]["truth"], "ORACLE_DRIFT")
                for name in ("engine", "fixture", "template/project/.agents"):
                    shutil.copytree(source / name, root / name)
            check(digest(inventory(root / "engine")) == spec["engine"], "ENGINE_DRIFT")
            for skill, (allowed, *_) in SCENARIOS.items():
                capacity(output, timing)
                result = exercise(binary, root, spec, skill, truth[allowed])
                check(all(r["session_hash"] != result["session_hash"] for r in results), "REUSED_SESSION")
                results.append(result)
                write(output / f"{skill}.json", {**LABEL, **result})
            check(file_hash(binary) == launcher and digest(inventory(root / "engine")) == spec["engine"],
                  "PROBE_DRIFT")
        denied = [c["tool"] for r in results for c in r["calls"] if c["denied"]]
        check(sorted(denied) == sorted(challenges(spec["ids"])), "DENIAL_COVERAGE")
        report = {**LABEL, "status": "PASS", "version": VERSION, "launcher_sha256": launcher,
                  "script_sha256": file_hash(Path(__file__).resolve()), "input_manifest": pin,
                  "tested_commit": manifest["tested_commit"], "run_id": manifest["run_id"],
                  "utc": now(), "sessions": len(results), "native_skill_events": len(results),
                  "wire_requests": sum(r["wire_requests"] for r in results),
                  "allowed_reads": len(results), "denied": len(denied), "broker_enabled": False,
                  "case_sha256": inventory(output)}
        write(output / "result.json", report)
        write(output / "receipt.json", {"sha256": digest(report)})
        return report
    except BaseException as exc:
        write(output / "failure.json", {**LABEL, "reason": reason(exc), "completed": len(results),
                                        "utc": now(), "input_manifest": pin})
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True, help="trusted, sealed synthetic run")
    parser.add_argument("--out", type=Path, required=True, help="new private absolute directory")
    parser.add_argument("--manifest-sha256", required=True, help="previously recorded manifest digest")
    parser.add_argument("--timing", type=Path, help="optional workload coordination metadata")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.run, args.out, args.manifest_sha256, args.timing)))
    except Exception as exc:
        print(json.dumps({**LABEL, "status": "STOP", "reason": reason(exc)}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
