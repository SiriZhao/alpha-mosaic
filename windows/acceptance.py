"""Exercise a trusted Windows release from a fresh private path without a browser."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from uuid import uuid4


def is_ready(port: int) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/_stcore/health")
        result = connection.getresponse()
        return result.status == 200 and result.read(32).strip() == b"ok"
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def exercise(folder: Path, release: Path, previous: Path | None, results: dict[str, Any]) -> None:
    cwd = folder / "异地 调用"
    cwd.mkdir()
    base = folder / "运行 环境"
    home = folder / "研究 数据"
    cmd = str(release / "AlphaMosaic.cmd")
    env = {k: os.environ[k] for k in (
        "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "USERPROFILE",
        "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "PROCESSOR_ARCHITECTURE",
        "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "NUMBER_OF_PROCESSORS",
    ) if k in os.environ}
    env.update(ALPHAMOSAIC_WINDOWS_ROOT=str(base), ALPHAMOSAIC_HOME=str(home),
               ALPHAMOSAIC_NO_BROWSER="1", UV_LINK_MODE="hardlink", UV_OFFLINE="1")
    version = json.loads((release / "release.json").read_bytes())["version"]
    results.update(version=version,
                   release_sha256=hashlib.sha256((release / "release.json").read_bytes()).hexdigest())

    def save() -> None:
        (folder / "result.json").write_text(json.dumps(results, indent=2), "utf-8")

    def invoke(label: str, *args: str, expected: int = 0, entry: str = cmd,
               variables: dict[str, str] | None = None) -> bytes:
        start = time.monotonic()
        proc = subprocess.run([entry, *args], cwd=cwd, env=variables or env, timeout=600,
                              capture_output=True, stdin=subprocess.DEVNULL)
        results[label] = {"exit": proc.returncode, "seconds": round(time.monotonic() - start, 2)}
        save()
        if proc.returncode != expected:
            raise RuntimeError(f"{label} exited {proc.returncode}, expected {expected}")
        return proc.stdout

    invoke("missing_uv", "doctor", expected=2,
           variables={**env, "PATH": str(Path(env["SYSTEMROOT"]) / "System32")})
    example = invoke("static_example", "--offline", "example", "--no-browser")
    page = release / f"alphamosaic-research-{version}.html"
    assert Path(example.decode("utf-8").strip()) == page and page.is_file()
    assert not home.exists() and not (base / "versions").exists()
    if previous:
        old = json.loads(invoke("before", "doctor", entry=str(previous / "AlphaMosaic.cmd")))
        results["before"]["version"] = old["version"]
    bad_path = str(cwd / "obsolete")
    check = json.loads(invoke("install", "doctor", variables={
        **env, "VIRTUAL_ENV": bad_path, "PYTHONHOME": bad_path, "PYTHONPATH": bad_path,
    }))
    assert check["version"] == version and check["mode"] == "RESEARCH_ONLY"
    assert Path(check["code"]).is_relative_to(base) and Path(check["home"]) == home
    results["install"].update(isolated=True, mode=check["mode"], strategies=check["strategies"])
    invoke("invalid_cli", "--offline", "cli", "unknown-command", expected=2)
    help_text = invoke("cli_help", "--offline", "cli", "--help")
    assert b"study" in help_text and b"terminal" in help_text
    with socket.socket() as foreign:
        foreign.bind(("127.0.0.1", 0))
        foreign.listen(1)
        occupied = foreign.getsockname()[1]
        invoke("port_busy", "terminal", "--port", str(occupied), "--no-browser", expected=1)
        assert foreign.getsockname()[1] == occupied
    contaminated = folder / "损坏 包"
    contaminated.mkdir()
    for name in [*json.loads((release / "release.json").read_bytes())["sha256"], "release.json"]:
        assert Path(name).name == name
        content = (release / name).read_bytes()
        (contaminated / name).write_bytes(content if name != "terminal.txt" else b"truncated")
    invoke("broken_lock", "doctor", entry=str(contaminated / "AlphaMosaic.cmd"), expected=1)

    # Run the exact launcher with a direct process handle so fault injection
    # terminates only this owned supervisor. The no-argument .cmd takes the
    # browser-suppressed double-click path while that instance is running.
    bootstrap = subprocess.check_output(
        ["uv", "python", "find", "--system", "3.12"], env=env, cwd=cwd, encoding="utf-8",
    ).strip()
    for phase in ("first", "restart"):
        start = time.monotonic()
        with subprocess.Popen(
            [bootstrap, "-I", "-X", "utf8", str(release / "launcher.py"),
             "--offline", "terminal", "--no-browser"], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as owner:
            port = 0
            try:
                while time.monotonic() - start < 140 and owner.poll() is None:
                    for file in (base / "locks").glob("*.json"):
                        candidate = json.loads(file.read_bytes())["port"]
                        if candidate and is_ready(candidate):
                            port = candidate
                            break
                    if port:
                        break
                    time.sleep(0.25)
                assert port and is_ready(port), "No healthy terminal"
                results[phase] = {"health": 200, "port": port,
                                  "seconds": round(time.monotonic() - start, 2)}
                if phase == "first":
                    invoke("duplicate", "--offline", "terminal", "--no-browser")
                    invoke("double_click_route", expected=0)
                    invoke("protect_active", "--offline", "uninstall", expected=1)
                    assert is_ready(port)
            finally:
                if owner.poll() is None:
                    owner.terminate()
                    owner.wait(timeout=10)
            deadline = time.monotonic() + 10
            while is_ready(port) and time.monotonic() < deadline:
                time.sleep(0.25)
            assert not is_ready(port), "Orphan HTTP service"
            results[phase]["released"] = True
            save()
        if phase == "first":
            data = json.loads(invoke("fixture", "cli", "research-demo", "--sessions", "100"))
            assert data["data_quality"] == ["FIXTURE"]
    assert json.loads(invoke("reopen", "--offline", "doctor"))["datasets"] == 1
    if previous:
        old = json.loads(invoke("rollback", "--offline", "doctor",
                                entry=str(previous / "AlphaMosaic.cmd")))
        assert old["version"] == results["before"]["version"] and old["datasets"] == 1
    pointer, = (base / "versions").glob(version + "-*/active.json")
    assert pointer.resolve().is_relative_to(folder)
    pointer.rename(pointer.with_name("original.json"))
    with pointer.open("xb") as invalid:
        invalid.write(b"{")
    invoke("broken_cache", "doctor", expected=1)
    invoke("repair", "--offline", "repair")
    invoke("uninstall", "--offline", "uninstall")
    assert home.is_dir() and not pointer.exists()
    assert json.loads(invoke("restored", "--offline", "doctor"))["datasets"] == 1
    # A previously prepared release must not consult an unrelated repo's uv,
    # Python or dotenv settings, or need the original package cache again.
    for name, text in {
        ".python-version": "3.9", ".env": "ALPHAMOSAIC_HOME=wrong-location\n",
        "pyproject.toml": "[invalid config", "uv.toml": "[invalid config",
    }.items():
        (cwd / name).write_text(text, "utf-8")
    clean_cache = folder / "空缓存"
    hostile = {
        **env, "UV_CACHE_DIR": str(clean_cache), "UV_NO_INDEX": "1", "PIP_NO_INDEX": "1",
        "UV_PROJECT": bad_path, "UV_PROJECT_ENVIRONMENT": bad_path, "UV_WORKING_DIRECTORY": bad_path,
        "UV_CONFIG_FILE": str(cwd / "uv.toml"), "UV_ENV_FILE": str(cwd / ".env"),
        "UV_PYTHON": "3.9", "UV_PYTHON_PREFERENCE": "only-managed", "UV_REQUIRE_VIRTUALENV": "1",
        "UV_LOCKED": "1", "UV_FROZEN": "1", "UV_NO_CONFIG": "0", "UV_WITH": "missing-not-used",
        "UV_TARGET": bad_path, "UV_PREFIX": bad_path, "VIRTUAL_ENV": bad_path,
        "PYTHONHOME": bad_path, "PYTHONPATH": bad_path, "CONDA_PREFIX": bad_path,
        "HTTPS_PROXY": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1",
    }
    assert not clean_cache.exists()
    report = json.loads(invoke("empty_cache", "--offline", "doctor", variables=hostile))
    assert report["version"] == version and Path(report["home"]) == home
    assert Path(report["code"]).is_relative_to(base) and report["datasets"] == 1
    assert not Path(bad_path).exists()
    logs = list((base / "logs").glob("*.log"))
    assert logs
    for logfile in logs:
        assert not re.search(r"(?i)([a-z]:\\|token|password|@|unknown-command)",
                             logfile.read_text("utf-8"))
    results.update(log_scan="PASS", log_count=len(logs), status="PASS",
                   browser_rendering="NOT_TESTED_HERE")
    save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if sys.platform != "win32" or not __debug__:
        parser.error("Use Windows Python without -O")
    options.output.mkdir(parents=True, exist_ok=False)
    summary = {"run_id": uuid4().hex, "status": "FAIL"}
    exercise(options.output.resolve(), options.release.resolve(),
             options.previous.resolve() if options.previous else None, summary)
    print(json.dumps(summary, indent=2))
