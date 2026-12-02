"""Fixed-command bridge for the official TradingAgents CLI.

The parent adapter supplies only a bounded prompt and a selected, pre-audited
runtime mode.  This module never evaluates a caller-provided shell command.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any

MAX_PROMPT = 4000
SUPPORTED_DISTRIBUTIONS = {"Ubuntu-24.04"}


def _request() -> dict[str, Any]:
    value = json.load(sys.stdin)
    if not isinstance(value, dict):
        raise ValueError("worker request must be an object")
    prompt = value.get("prompt")
    runtime = value.get("runtime")
    distribution = value.get("distribution", "Ubuntu-24.04")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT:
        raise ValueError("prompt must be a bounded non-empty string")
    if runtime not in {"native", "wsl2"}:
        raise ValueError("runtime must be native or wsl2")
    if distribution not in SUPPORTED_DISTRIBUTIONS:
        raise ValueError("unsupported WSL distribution")
    return {"prompt": prompt.strip(), "runtime": runtime, "distribution": distribution}


def _command(request: dict[str, Any]) -> list[str]:
    args = ["-p", request["prompt"], "--json"]
    if request["runtime"] == "wsl2":
        if shutil.which("wsl.exe") is None and os.name == "nt":
            raise FileNotFoundError("wsl.exe is unavailable")
        return ["wsl.exe", "--distribution", request["distribution"], "--exec", "tradingagents", *args]
    if shutil.which("tradingagents") is None:
        raise FileNotFoundError("official tradingagents executable is unavailable")
    return ["tradingagents", *args]


def main() -> int:
    try:
        request = _request()
        command = _command(request)
        environment = {
            key: value
            for key in ("PATH", "HOME", "USERPROFILE", "TRADINGAGENTS_HOME")
            if (value := os.environ.get(key)) is not None
        }
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            env=environment,
        )
        stdout, stderr = process.communicate()
        if stdout:
            sys.stdout.buffer.write(stdout.encode("utf-8", errors="replace"))
            sys.stdout.buffer.flush()
        if stderr:
            sys.stderr.buffer.write(stderr.encode("utf-8", errors="replace"))
            sys.stderr.buffer.flush()
        return process.returncode
    except Exception as exc:
        # Keep diagnostics machine-readable and free of environment values.
        print(json.dumps({"worker_error": type(exc).__name__}), file=sys.stderr)
        return 127


if __name__ == "__main__":
    raise SystemExit(main())
