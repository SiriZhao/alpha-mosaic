"""Fixed, budgeted bridge for native and WSL2 TradingAgents installations."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_PROMPT = 4000
SUPPORTED_DISTRIBUTIONS = {"Ubuntu-24.04"}
PROVIDER_KEYS = (
    "TAURIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY",
    "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY", "TRADINGAGENTS_MODEL_API_KEY",
)
MODEL_SETTINGS = ("TRADINGAGENTS_MODEL", "TRADINGAGENTS_BASE_URL")
WORKER_ENV = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TRADINGAGENTS_HOME", *MODEL_SETTINGS, *PROVIDER_KEYS)


def _request() -> dict[str, Any]:
    value = json.load(sys.stdin)
    if not isinstance(value, dict):
        raise ValueError("worker request must be an object")
    prompt = value.get("prompt")
    runtime = value.get("runtime")
    distribution = value.get("distribution", "Ubuntu-24.04")
    deadline = value.get("timeout_seconds", 900)
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT:
        raise ValueError("prompt must be a bounded non-empty string")
    if runtime not in {"native", "wsl2"}:
        raise ValueError("runtime must be native or wsl2")
    if distribution not in SUPPORTED_DISTRIBUTIONS:
        raise ValueError("unsupported WSL distribution")
    if not isinstance(deadline, int) or not 30 <= deadline <= 3600:
        raise ValueError("invalid deadline")
    return {"prompt": prompt.strip(), "runtime": runtime, "distribution": distribution, "timeout_seconds": deadline}


def local_cli() -> Path | None:
    """Only look inside the interpreter's installation, never in a task directory."""
    binary = Path(sys.prefix) / "share/alphamosaic/tradingagents/node_modules/.bin/tradingagents"
    # A .bin symlink created by WSL raises WinError 1920 when Windows follows it.
    # The package manifest is a regular file on both filesystems.
    manifest = binary.parents[1] / "@tauric/tradingagents/package.json"
    if not manifest.is_file() or (os.name != "nt" and not shutil.which(str(binary))):
        return None
    return binary


def cli_prefix(runtime: str, distribution: str) -> list[str]:
    binary = local_cli()
    if runtime == "wsl2":
        program = "tradingagents"
        if binary and os.name == "nt" and len(binary.drive) == 2:
            program = f"/mnt/{binary.drive[0].lower()}/" + "/".join(binary.parts[1:])
        return ["wsl.exe", "--distribution", distribution, "--exec", program]
    if binary:
        return [str(binary)]
    program = shutil.which("tradingagents")
    if program is None:
        raise FileNotFoundError("official tradingagents executable is unavailable")
    return [program]


def _command(request: dict[str, Any]) -> list[str]:
    return [
        *cli_prefix(request["runtime"], request["distribution"]),
        "-p", request["prompt"], "--json",
        "--limit", f"question.time={request['timeout_seconds'] - 5}s",
        "--limit", "question.steps=30",
        "--limit", "question.tokens=50000",
    ]


def main() -> int:
    try:
        request = _request()
        command = _command(request)
        environment = {key: os.environ[key] for key in WORKER_ENV if key in os.environ}
        environment["TRADINGAGENTS_SYNC"] = "off"
        environment["TRADINGAGENTS_NO_UPDATE_CHECK"] = "1"
        if request["runtime"] == "wsl2":
            # WSL imports only explicitly selected variable names. No tokens
            # are serialized into the request, process arguments or task DB.
            names = [key for key in (*PROVIDER_KEYS, *MODEL_SETTINGS, "TRADINGAGENTS_SYNC", "TRADINGAGENTS_NO_UPDATE_CHECK") if key in environment]
            if "TRADINGAGENTS_HOME" in environment:
                names.append("TRADINGAGENTS_HOME/p")
            environment["WSLENV"] = ":".join(names)
        # The outer supervisor owns the stream pipes and the process group.
        return subprocess.run(command, stdin=subprocess.DEVNULL, shell=False, check=False, env=environment).returncode
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({"worker_error": type(exc).__name__}), file=sys.stderr)
        return 127


if __name__ == "__main__":
    raise SystemExit(main())
