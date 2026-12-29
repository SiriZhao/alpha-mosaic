"""Check an empty isolated host before reserving any AlphaMosaic evaluation slot.

No prompt, thread, MCP server, account changes or model call. The optional
quota read runs only after isolated Codex reports ChatGPT authentication.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

from alphamosaic.common.paths import unredirected
from scripts import opencode_probe
from scripts import verify_agent_hosts as probe
from scripts.codex_eval import host
from scripts.codex_eval.records import reason
from scripts.codex_eval.storage import (
    Record,
    check,
    digest,
    directory,
    isolated,
    now,
    write,
)


def metadata(channel: probe.ControlChannel, home: Path) -> None:
    init = channel.request("initialize", clientInfo={"name": "am_check", "version": "1"},
                           capabilities={"experimentalApi": True})
    check(Path(init["codexHome"]).resolve() == home, "HOST_HOME")
    # Use exactly the same subscription gate as live dispatch. Discard private values.
    host.quota(channel)
    models = channel.request("model/list", includeHidden=False)["data"]
    selected = [m for m in models if m["model"] == m["id"] == host.ASTRA]
    check(len(selected) == 1 and not selected[0].get("defaultServiceTier")
          and host.EFFORT in {v["reasoningEffort"] for v in selected[0]["supportedReasoningEfforts"]},
          "REQUIRED_MODEL_UNAVAILABLE")


def codex(root: Path, check_quota: bool) -> Record:
    result: Record = {"status": "BLOCKED", "isolated_login": "UNKNOWN", "quota": "NOT_CHECKED",
                      "requested_model": host.ASTRA, "effort": host.EFFORT, "model_list": "NOT_CHECKED"}
    try:
        version = host.fingerprint(root)["version"]
        result["version"] = version
        check(version, "CODEX_NOT_INSTALLED_OR_UNKNOWN_VERSION")
        check(version == host.SUPPORTED, "UNSUPPORTED_CODEX_VERSION")
        cmd, env = host.environment(root, live=True)  # Executes only login status.
        result["isolated_login"] = "CHATGPT"
        check(check_quota, "QUOTA_READ_NOT_REQUESTED")
        result["quota"] = "UNCONFIRMED"
        with probe.launch(cmd, root / "project", env) as process:
            channel = probe.ControlChannel(process, "codex")
            metadata(channel, Path(env["CODEX_HOME"]))
        check(process.returncode == 0, "APP_SERVER_EXIT")
        result.update(status="METADATA_CONFIRMED", quota="INCLUDED_ONLY", model_list="MATCHED")
    except Exception as exc:
        result["reason"] = reason(exc)
        if result["reason"] == "ISOLATED_CHATGPT_LOGIN_UNAVAILABLE":
            result["isolated_login"] = "UNAVAILABLE"
    return result


def opencode(root: Path) -> Record:
    # OpenCode's credential list is not a subscription or spending-control receipt.
    result: Record = {"status": "BLOCKED", "reason": "INCLUDED_USAGE_UNCONFIRMED",
                      "credentials": "UNKNOWN", "openai_provider": "UNKNOWN"}
    try:
        binary = str(opencode_probe.executable())
        env = isolated(root / "home")
        sink = "http://127.0.0.1:1"
        env.update(HTTPS_PROXY=sink, HTTP_PROXY=sink, ALL_PROXY=sink,
                   OPENCODE_DISABLE_PROJECT_CONFIG="1", OPENCODE_DISABLE_EXTERNAL_SKILLS="1",
                   OPENCODE_DISABLE_SHARE="1", OPENCODE_DISABLE_WATCHER="1",
                   OPENCODE_DISABLE_LSP_DOWNLOAD="1", GIT_CEILING_DIRECTORIES=str(root),
                   OPENCODE_CONFIG_CONTENT=json.dumps({"share": "disabled", "autoupdate": False,
                                                       "plugin": [], "permission": "deny"}))
        project = root / "project"
        check(probe.run([binary, "--version", "--pure"], project, env).strip() == opencode_probe.VERSION,
              "UNSUPPORTED_OPENCODE_VERSION")
        result["version"] = opencode_probe.VERSION
        auth = probe.run([binary, "auth", "list", "--pure"], project, env)
        if re.search(r"\b0 credentials\b", auth):
            result["credentials"] = "NONE"
        listing = subprocess.run([binary, "models", "openai", "--pure"], cwd=project, env=env,
                                 stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        if listing.returncode == 1 and b"Provider not found: openai" in listing.stdout + listing.stderr:
            result["openai_provider"] = "NOT_FOUND"
        elif not listing.returncode and b"openai/" in listing.stdout:
            result["openai_provider"] = "LISTED"
    except Exception as exc:
        result["reason"] = reason(exc)
    return result


def inspect(output: Path, *, check_quota: bool = False, include_opencode: bool = False) -> Record:
    repo = next((p for p in output.parents if (p / ".git").exists()), None)
    check((not repo or output.is_relative_to(repo / "runtime")) and output == unredirected(output)
          and ".git" not in (s.lower() for s in output.parts)
          and not any((p / "manifest.json").exists() for p in output.parents), "PRIVATE_OUTPUT_REQUIRED")
    directory(output)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        root = Path(tmp)
        (root / "codex/project/.git").mkdir(parents=True)
        result = codex(root / "codex", check_quota)
        hosts = {"codex": result}
        if include_opencode:
            (root / "opencode/project/.git").mkdir(parents=True)
            hosts["opencode"] = opencode(root / "opencode")
    status = {"status": result["status"], "hosts": hosts, "utc": now(),
              "model_turns": "NOT_RUN", "automatic_skill_choice": "NOT_VERIFIED",
              "reserved_slots": 0, "source": "ISOLATED_METADATA_ONLY"}
    write(output / "result.json", status)
    write(output / "receipt.json", {"sha256": digest(status)})
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new private absolute directory")
    parser.add_argument("--check-quota", action="store_true", help="read Codex account limits if signed in")
    parser.add_argument("--include-opencode", action="store_true", help="inspect isolated OpenCode metadata")
    args = parser.parse_args()
    try:
        result = inspect(args.out, check_quota=args.check_quota, include_opencode=args.include_opencode)
        print(json.dumps(result))
        return 0 if result["status"] == "METADATA_CONFIRMED" else 3
    except Exception as exc:
        print(json.dumps({"status": "STOP", "reason": reason(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
