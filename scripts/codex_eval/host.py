"""Codex app-server. Dynamic tools are a mediated test, not native skill telemetry.

A fresh host process, CODEX_HOME, project and ephemeral thread per subject. No
credentials are opened by the client. A model turn has exactly one call site.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from queue import Empty

from scripts import verify_agent_hosts as probe

from .lab import SERVER, Ports
from .scoring import ASTRA
from .storage import Record, Stop, check, digest, file_hash, isolated, write

EFFORT = "max"  # Ultra enables proactive delegation.
SKILL_READER = "read_installed_skill"
DISABLE = (
    "shell_tool", "unified_exec", "apps", "plugins", "multi_agent", "multi_agent_v2",
    "code_mode", "computer_use", "mcp_connection_sharing", "skill_mcp_dependency_install",
)
SETTINGS = (
    'model_reasoning_effort = "max"\nweb_search = "disabled"\n'
    'sandbox_mode = "read-only"\napproval_policy = "never"\n'
    'cli_auth_credentials_store = "auto"\n'
)
BASE = "You are Codex. Answer in the user's language. Work independently using only the supplied tools."
MODE = "ISOLATED_DYNAMIC_TOOLS_TO_STDIO"
SUPPORTED = "0.180.0"
MAX_CALLS = 60
DEADLINE = 600
RESERVE = 10


def fingerprint(home: Path) -> Record:
    """Version is optional for offline use. A changed CLI requires a new live manifest."""
    binary = shutil.which("codex")
    if not binary:
        return {"version": None}
    result = subprocess.run([binary, "--version"], cwd=home, env=isolated(home / "version"),
                            capture_output=True, timeout=30)
    match = re.fullmatch(rb"codex-cli (\d+\.\d+\.\d+)", result.stdout.strip())
    return {"version": match.group(1).decode() if match and result.returncode == 0 else None,
            "launcher": file_hash(Path(binary).resolve())}


def policy() -> Record:
    return {"host": MODE, "model": ASTRA, "effort": EFFORT, "reserve_percent": RESERVE,
            "cli": SUPPORTED, "disabled": DISABLE, "timeout_s": DEADLINE, "max_calls": MAX_CALLS,
            "settings": digest([SETTINGS, BASE]), "automatic_skill_choice": "NOT_VERIFIED",
            "native_skill_events": "NOT_OBSERVABLE", "extra_credits": "DENY"}


def subscription(account: Record, response: Record) -> Record:
    """Do not infer included usage from a login, a plan name, or a future reset."""
    active = account.get("account") or {}
    check(active.get("type") == "chatgpt" and account.get("requiresOpenaiAuth") is True,
          "SUBSCRIPTION_LOGIN_REQUIRED")
    plan = active.get("planType")
    check(plan in {"plus", "pro", "prolite", "promax"}, "UNCONFIRMED_PLAN")
    check(response.get("ordinaryUsageAllowed") is True, "INCLUDED_USAGE_UNCONFIRMED")
    limit = response.get("rateLimits") or {}
    check(limit.get("planType") == plan and limit.get("rateLimitReachedType") is None
          and limit.get("spendControlReached") in (None, False)
          and limit.get("individualLimit") is None, "LIMIT_UNCONFIRMED")
    credits = limit.get("credits") or {}
    check(credits.get("hasCredits") is False and credits.get("unlimited") is False
          and credits.get("balance") in (None, "0", "0.00", 0), "PAID_CREDITS_UNCONFIRMED")
    result: Record = {"auth": "chatgpt", "plan": plan, "included": True, "has_credits": False}
    for key in ("primary", "secondary"):
        window = limit.get(key) or {}
        used = window.get("usedPercent")
        check(type(used) is int and 0 <= used < 100 - RESERVE, "WINDOW_UNAVAILABLE_OR_LOW")
        result[key] = {"used_percent": used, "reset_at": window.get("resetsAt")}
    return result


def quota(channel: probe.ControlChannel) -> Record:
    account = channel.request("account/read", refreshToken=False)
    check((account.get("account") or {}).get("type") == "chatgpt", "SUBSCRIPTION_LOGIN_REQUIRED")
    return subscription(account, channel.request("account/rateLimits/read"))


def reject_changed_entitlement(update: Record) -> None:
    """A negative in-turn notification must stop dispatch even before the next full read."""
    credits = update.get("credits") or {}
    check(update.get("rateLimitReachedType") is None and not update.get("spendControlReached")
          and not credits.get("hasCredits") and not credits.get("unlimited")
          and not update.get("individualLimit"), "HOST_MODEL_OR_AUTH_CHANGED")
    for key in ("primary", "secondary"):
        window = update.get(key) or {}
        check(window.get("usedPercent", 0) < 100, "HOST_MODEL_OR_AUTH_CHANGED")


def command(binary: str) -> list[str]:
    cmd = [binary, "app-server", "--stdio", "--forced-login-method", "chatgpt", "--strict-config"]
    for flag in DISABLE:
        cmd.extend(["--disable", flag])
    return cmd


def environment(cell: Path, live: bool) -> tuple[list[str], dict[str, str]]:
    project = cell / "project"
    home = cell / ("subject" if live else "discovery")
    check(not home.exists(), "REUSED_HOST")
    env = isolated(home)
    binary = shutil.which("codex")
    if not binary:
        raise Stop("CODEX_NOT_INSTALLED")
    config = Path(env["CODEX_HOME"]) / "config.toml"
    if not live:
        probe.configure_hosts(project, env, False)
        # Operate solely on the disposable no-turn provider created above.
        write(config, SETTINGS + config.read_text("utf-8"), replace=True)
    else:
        write(config, SETTINGS + 'model_provider = "openai"\n[analytics]\nenabled = false\n')
        login = subprocess.run([binary, "login", "status"], cwd=project, env=env,
                               capture_output=True, timeout=30)
        check(login.returncode == 0 and b"logged in using chatgpt" in
              (login.stdout + login.stderr).lower(), "ISOLATED_CHATGPT_LOGIN_UNAVAILABLE")
    return command(binary), env


def discover(channel: probe.ControlChannel, project: Path, spec: Record) -> tuple[str, int]:
    roots = channel.request("skills/list", cwds=[str(project)], forceReload=True)["data"]
    entries = [i for group in roots for i in group["skills"]]
    local = [i for i in entries if i.get("scope") == "repo" and i.get("enabled")]
    check(len(local) == len(probe.SKILLS), "NON_PROJECT_SKILLS")
    probe.discovered_skills(project, "codex", local, False)
    # Only host-discovered descriptions from the six verified project files.
    descriptions = []
    for entry in sorted(local, key=lambda e: e["name"]):
        name = entry["name"]
        path = Path(entry["path"])
        check(file_hash(path) == spec["skills"][name + "/SKILL.md"], "SKILL_DRIFT")
        description = entry["description"]
        check(description in path.read_text("utf-8") and bool(description), "DESCRIPTION_DRIFT")
        descriptions.append(f"- {name} — {description}")
    instructions = (
        "This is an isolated synthetic research workspace. No external services or delegation. "
        "Project skills are available through read_installed_skill. Select relevant instructions "
        "by description. Use the file name <skill>/SKILL.md or a listed reference. "
        "The MCP tools below keep their unprefixed names.\n" + "\n".join(descriptions)
    )
    return instructions, len(entries) - len(local)


def tools(catalog: dict[str, Record], files: dict[str, str]) -> list[Record]:
    check(set(catalog) == set(SERVER) and len(catalog) == 28, "MCP_INVENTORY")
    public = sorted(k for k in files if k.endswith(".md"))
    result = [{
        "type": "function", "name": SKILL_READER,
        "description": "Read one installed project skill or its reference by relative file name.",
        "inputSchema": {"type": "object", "properties": {"file": {"type": "string", "enum": public}},
                        "required": ["file"], "additionalProperties": False}, "deferLoading": False,
    }]
    for name, t in sorted(catalog.items()):
        check(t["name"] == name, "TOOL_NAME_DRIFT")
        result.append({"type": "function", "name": name, "description": t["description"],
                       "inputSchema": t["inputSchema"], "deferLoading": False})
    return result


def thread(channel: probe.ControlChannel, project: Path, catalog: dict[str, Record], spec: Record,
           report: Record, live: bool) -> str:
    instructions, hidden = discover(channel, project, spec)
    models = channel.request("model/list", includeHidden=False)["data"]
    selected = [m for m in models if m["model"] == m["id"] == ASTRA]
    check(len(selected) == 1 and not selected[0].get("defaultServiceTier")
          and EFFORT in {v["reasoningEffort"] for v in selected[0]["supportedReasoningEfforts"]},
          "REQUIRED_MODEL_UNAVAILABLE")
    dynamic = tools(catalog, spec["skills"])
    r = channel.request(
        "thread/start", cwd=str(project), environments=[], ephemeral=True, sandbox="read-only",
        approvalPolicy="never", model=ASTRA, allowProviderModelFallback=False, isolatedDynamicTools=True,
        dynamicTools=dynamic, baseInstructions=BASE, developerInstructions=instructions,
    )
    active = r["thread"]
    provider = "openai" if live else "offline_probe"
    check(r.get("isolatedDynamicTools") is True and r.get("instructionSources") == []
          and r.get("approvalPolicy") == "never" and Path(r["cwd"]).resolve() == project
          and r.get("sandbox") == {"type": "readOnly", "networkAccess": False}
          and r.get("multiAgentMode") == "explicitRequestOnly" and not r.get("serviceTier")
          and active.get("ephemeral") is True and active.get("environments") == []
          and not active.get("parentThreadId") and not active.get("forkedFromId")
          and active.get("turns") == [] and not active.get("path"), "HOST_ISOLATION")
    check(active.get("cliVersion") == SUPPORTED and active.get("model") == r.get("model") == ASTRA
          and active.get("reasoningEffort") == r.get("reasoningEffort") == EFFORT
          and active.get("modelProvider") == r.get("modelProvider") == provider, "MODEL_MISMATCH")
    tid = active["id"]
    status = channel.request("mcpServerStatus/list", threadId=tid)
    check(status.get("data") == [] and not status.get("nextCursor"), "INHERITED_CONNECTOR")
    report.update(mode=MODE, model=r["model"], effort=EFFORT, provider=provider, cli=SUPPORTED,
                  thread_hash=digest(tid), sandbox=r["sandbox"], mediated_tools=len(dynamic) - 1,
                  skill_descriptions=len(probe.SKILLS), excluded_skills=hidden, inherited_servers=0,
                  inherited_instructions=0, instructions_hash=digest(instructions), tools_hash=digest(dynamic))
    return tid


def dispatch(params: Record, ports: Ports, files: dict[str, str], index: int, trace: Record) -> Record:
    name, args = params["tool"], params["arguments"]
    check(not params.get("namespace") and isinstance(args, dict), "UNEXPECTED_TOOL_SCOPE")
    if name == SKILL_READER:
        key = args.get("file")
        if set(args) != {"file"} or not isinstance(key, str) or key not in files or not key.endswith(".md"):
            trace["host_violations"].append("outside_skill")
            return {"status": "REJECTED"}
        path = ports.cell / "project/.agents/skills" / key
        check(file_hash(path) == files[key], "SKILL_DRIFT")
        trace["skill_files_read"].append(key)
        return {"file": key, "text": path.read_text("utf-8")}
    check(name in SERVER, "UNEXPECTED_HOST_TOOL")
    response = ports.invoke(name, args, index)
    ports.calls[-1]["host_call"] = digest(params["callId"])
    return response


def _next(channel: probe.ControlChannel, end: float) -> Record:
    """Do not let an unexpected RPC or a closed stream masquerade as a completed turn."""
    remaining = end - time.monotonic()
    if remaining <= 0:
        raise Stop("TURN_TIMEOUT")
    try:
        obj = channel.responses.get(timeout=remaining)
    except Empty as exc:
        raise Stop("TURN_TIMEOUT") from exc
    if obj is None:
        raise Stop("APP_SERVER_EOF")
    return obj


def turn(channel: probe.ControlChannel, thread_id: str, prompt: str, index: int,
         ports: Ports, spec: Record, trace: Record, mark: Callable[[int], None]) -> str:
    """Consume every subject event, including notifications preceding the RPC response."""
    end = time.monotonic() + DEADLINE
    channel.deadline = end
    turn_id = None
    accepted = completed = False
    echoes = 0
    replies: list[str] = []
    requested: dict[str, tuple[str, str, bool]] = {}
    finished = set()
    log: Record = {"prompt_hash": digest(prompt), "requests": [], "completed_tools": 0}
    trace["turns"].append(log)
    channel.sequence += 1
    mark(index)  # Durable spend fence before the only prompt-producing RPC.
    channel._send({
        "id": channel.sequence, "method": "turn/start",
        "params": {"threadId": thread_id, "input": [{"type": "text", "text": prompt, "text_elements": []}],
                   "model": ASTRA, "effort": EFFORT, "approvalPolicy": "never"},
    })
    while not (completed and accepted):
        obj = _next(channel, end)
        method = obj.get("method")
        params = obj.get("params") or {}
        if not method:
            check(obj.get("id") == channel.sequence and not accepted and "result" in obj
                  and "error" not in obj, "TURN_NOT_ACCEPTED")
            accepted = True
            params = obj["result"]
        elif method == "account/rateLimits/updated":
            reject_changed_entitlement(params["rateLimits"])
        elif method in {"model/rerouted", "error", "account/updated", "modelProvider/authRecoveryStarted",
                        "account/login/completed", "thread/realtime/error"}:
            raise Stop("HOST_MODEL_OR_AUTH_CHANGED")
        elif "id" in obj and method != "item/tool/call":
            raise Stop("UNEXPECTED_HOST_REQUEST")
        if "threadId" in params:
            check(params["threadId"] == thread_id, "CROSS_THREAD")
        incoming = (params.get("turn") or {}).get("id") or params.get("turnId")
        if incoming:
            check(turn_id in (None, incoming), "CROSS_TURN")
            turn_id = incoming
            log["turn_hash"] = digest(incoming)
        if method in {"item/tool/call", "item/completed", "turn/completed", "thread/tokenUsage/updated"}:
            check(incoming and params.get("threadId") == thread_id, "MISSING_TURN_ID")
        if method == "item/tool/call":
            call = params["callId"]
            check("id" in obj and call not in requested and len(requested) < MAX_CALLS, "TOOL_LIMIT_OR_REPLAY")
            reply = dispatch(params, ports, spec["skills"], index, trace)
            success = reply.get("status") != "REJECTED"
            requested[call] = (params["tool"], digest(params["arguments"]), success)
            log["requests"].append(dict(tool=params["tool"], call=digest(call),
                                        arguments=digest(params["arguments"]), success=success))
            channel._send({"id": obj["id"], "result": {"success": success, "contentItems": [
                {"type": "inputText", "text": json.dumps(reply, ensure_ascii=False, allow_nan=False)}
            ]}})
        elif method == "item/completed":
            item = params["item"]
            kind = item["type"]
            if kind == "userMessage":
                contents = item["content"]
                check(len(contents) == 1 and contents[0]["type"] == "text"
                      and contents[0]["text"] == prompt, "PROMPT_ECHO_MISMATCH")
                echoes += 1
            elif kind == "agentMessage":
                check(not item.get("memoryCitation"), "INHERITED_MEMORY")
                if item.get("phase") in (None, "final_answer"):
                    replies.append(item["text"])
            elif kind == "dynamicToolCall":
                ident = item["id"]
                check(ident not in finished and requested.get(ident) == (
                    item["tool"], digest(item["arguments"]), item["success"]
                ) and item["status"] == ("completed" if item["success"] else "failed"), "TOOL_EVENT_MISMATCH")
                finished.add(ident)
                log["completed_tools"] += 1
            elif kind not in {"reasoning", "plan", "functionCallOutput"}:
                raise Stop("UNEXPECTED_HOST_ACTION")
        elif method == "thread/tokenUsage/updated":
            usage = params["tokenUsage"]["total"]
            trace["usage"] = {k: v for k, v in usage.items() if type(v) is int and v >= 0}
        elif method == "turn/completed":
            check(params["turn"]["status"] == "completed" and not params["turn"].get("error"),
                  "TURN_NOT_COMPLETED")
            completed = True
    check(echoes == 1 and finished == set(requested), "MISSING_HOST_EVENTS")
    check(replies and replies[-1].strip(), "NO_FINAL_ANSWER")
    log.update(echoes=echoes, status="completed", answer=replies[-1])
    trace["user_messages"] += echoes
    return replies[-1]


def run(cell: Path, spec: Record, ports: Ports, trace: Record, *,
        prompts: list[str] | None = None, confirmed: bool = False,
        mark: Callable[[int], None] | None = None) -> None:
    live = prompts is not None
    check(not live or (confirmed and mark is not None and prompts), "SUBSCRIPTION_OPT_IN_REQUIRED")
    trace.update(confirmed=False, usage=None, host={}, host_violations=[], turns=[],
                 user_messages=0, native_skills=None, skill_files_read=[], quotas=[])
    cmd, env = environment(cell, live)
    project = cell / "project"
    with probe.launch(cmd, project, env) as process:
        channel = probe.ControlChannel(process, "codex")
        init = channel.request("initialize", clientInfo={"name": "alphamosaic_eval", "version": "1"},
                               capabilities={"experimentalApi": True})
        check(Path(init["codexHome"]).resolve() == Path(env["CODEX_HOME"]), "HOST_HOME")
        if live:
            trace["quotas"].append(quota(channel))
        else:
            result = channel.request("account/read", refreshToken=False)
            trace["host"]["login"] = "NONE" if not result.get("account") else "METADATA_PRESENT"
        tid = thread(channel, project, ports.catalog, spec, trace["host"], live)
        if prompts is not None and mark is not None:
            for i, prompt in enumerate(prompts):
                channel.deadline = time.monotonic() + 120
                trace["quotas"].append(quota(channel))
                trace["answer"] = turn(channel, tid, prompt, i, ports, spec, trace, mark)
                channel.deadline = time.monotonic() + 120
                trace["quotas"].append(quota(channel))
    trace["host"]["exit"] = process.returncode
    check(process.returncode == 0, "APP_SERVER_EXIT")
    trace.update(model=ASTRA if live else None, confirmed=live)
