"""Content-bound experiments. Only the two progress views and lease file are mutable."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from alphamosaic.common.locking import publish_snapshot
from alphamosaic.common.paths import unredirected
from scripts.verify_agent_hosts import isolated_environment

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SCHEMA = "am-codex-1"
Record = dict[str, Any]


class Stop(ValueError):
    """Short machine-readable reason. Never include host responses or private paths."""


def check(condition: Any, reason: str) -> None:
    if not condition:
        raise Stop(reason)


def now() -> str:
    return datetime.now(UTC).isoformat()


def encode(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def digest(obj: Any) -> str:
    return hashlib.sha256(obj if isinstance(obj, bytes) else encode(obj)).hexdigest()


def file_hash(path: Path) -> str:
    with unredirected(path).open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def read(path: Path) -> Any:
    return json.loads(unredirected(path).read_bytes())


def write(path: Path, value: Any, *, replace: bool = False) -> None:
    path = unredirected(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = (value.encode("utf-8") if isinstance(value, str)
            else json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False,
                            allow_nan=False).encode("utf-8")) + b"\n"
    check(replace or not path.exists(), "IMMUTABLE_ARTIFACT")
    with tempfile.NamedTemporaryFile(delete=False, dir=path.parent) as handle:
        temp = Path(handle.name)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        # The owner has the run lease. On Windows rename also refuses an existing name.
        if replace:
            publish_snapshot(temp, path)
        else:
            check(not path.exists(), "IMMUTABLE_ARTIFACT")
            os.rename(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def inventory(folder: Path) -> dict[str, str]:
    checked = unredirected(folder)
    result = {}
    for path in sorted(checked.rglob("*")):
        unredirected(path)
        if path.is_file():
            check(path.stat().st_nlink == 1, "SHARED_FILE")
            result[path.relative_to(checked).as_posix()] = file_hash(path)
    return result


def snapshot(folder: Path) -> Record:
    """Include receipt IDs, logical SQLite rows and file hashes. Never copy row payloads."""
    files = inventory(folder)
    databases: Record = {}
    for name in files:
        if not name.endswith(".sqlite"):
            continue
        check(name in {"mcp-jobs.sqlite", "lab/mcp-jobs.sqlite", "research_plans/plans.sqlite"},
              "UNKNOWN_DATABASE")
        db_uri = (folder / name).as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(db_uri, uri=True)) as db:
            check(db.execute("PRAGMA quick_check").fetchone() == ("ok",), "DATABASE_INTEGRITY")
            tables = {}
            for table, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'"):
                check(table in {"receipts", "plans", "events"}, "UNEXPECTED_TABLE")
                rows = list(db.execute(f"SELECT * FROM {table} ORDER BY rowid"))
                tables[table] = {"rows": len(rows), "sha256": digest(rows),
                                 "ids": [row[0] for row in rows]}
            databases[name] = tables
    return {"files": files, "sqlite": databases, "sha256": digest([files, databases])}


def isolated(home: Path, cache: Path | None = None) -> dict[str, str]:
    env = isolated_environment(unredirected(home))
    env.update(UV_OFFLINE="1", UV_PYTHON_DOWNLOADS="never", UV_LINK_MODE="copy",
               PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    if cache:
        env["UV_CACHE_DIR"] = str(unredirected(cache))
    return env


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True, encoding="utf-8",
                                   stderr=subprocess.DEVNULL).strip()


def build() -> Record:
    """Check source bytes even on a dirty development tree. Freeze the installed distributions."""
    import alphamosaic
    paths = [ROOT / name for name in (
        "install.py", "pyproject.toml", "uv.lock", "scripts/verify_agent_hosts.py",
        "scripts/selection_inputs.json", "scripts/selection_additional.json",
        "tests/test_agent_profile.py", "tests/test_study_workflow.py", "tests/test_opportunity_pipeline.py",
    )]
    for parent in (ROOT / "src/alphamosaic", ROOT / "skills", ROOT / "plugins/alphamosaic", HERE):
        paths.extend(f for f in parent.rglob("*") if f.is_file() and "__pycache__" not in f.parts
                     and (parent != HERE or f.suffix == ".py"))
    source = {p.relative_to(ROOT).as_posix(): file_hash(p) for p in sorted(paths)}
    deps = sorted((p.name, p.version) for p in importlib.metadata.distributions())
    check(sys.version_info[:2] == (3, 12) and Path(alphamosaic.__file__).resolve().parent ==
          ROOT / "src/alphamosaic", "NEED_LOCKED_EDITABLE_PY312")
    return {"schema": SCHEMA, "commit": git("rev-parse", "HEAD"), "version": alphamosaic.__version__,
            "python": platform.python_version(), "os": platform.system(), "deps": digest(deps),
            "source": digest(source), "lock": source["uv.lock"],
            "product": digest({k: v for k, v in source.items() if k.startswith(("src/", "skills/"))}),
            "scorer": digest({k: v for k, v in source.items()
                              if k.startswith("scripts/codex_eval/") and k.endswith(
                                  ("scoring.py", "actions.py", "answers.py", "bridge.py"))}),
            "dirty": bool(git("status", "--porcelain", "--untracked-files=normal"))}


def resources(root: Path) -> Record:
    result: Record = {"free_bytes": shutil.disk_usage(root).free, "cpus": os.cpu_count()}
    if os.name == "nt":
        import ctypes
        state = (ctypes.c_ulonglong * 8)()
        state[0] = 64
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
            result["memory_free_bytes"] = state[2]
    elif Path("/proc/meminfo").exists():
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                result["memory_free_bytes"] = int(line.split()[1]) * 1024
    return result


def capacity(root: Path, timing: Path | None = None) -> None:
    """Check between subjects only. Never write another task's coordination file."""
    available = resources(root)
    check(available["free_bytes"] >= 1024**3, "LOW_DISK")
    check(available.get("memory_free_bytes", 2 * 1024**3) >= 1024**3, "LOW_MEMORY")
    if timing is None and os.environ.get("LOCALAPPDATA"):
        timing = Path(os.environ["LOCALAPPDATA"]) / "SiriZhao/AstraRuns/20261229/robotics-timing.json"
    if not timing or not timing.is_file():
        return
    check(timing.name == "robotics-timing.json" and timing.stat().st_size < 8192, "TIMING_METADATA")
    entry = read(timing)
    if entry.get("host") and entry["host"].lower() != socket.gethostname().lower():
        return
    expires = datetime.fromisoformat(entry.get("expires_utc") or entry["expires_at_utc"])
    check(expires.tzinfo is not None, "NAIVE_TIMING_REQUEST")
    check(expires <= datetime.now(UTC), "ROBOTICS_TIMING_PAUSE")


def directory(root: Path) -> Path:
    check(root.is_absolute(), "ABSOLUTE_DIRECTORY_REQUIRED")
    unredirected(root)
    check(not root.exists(), "NEW_DIRECTORY_REQUIRED")
    root.mkdir(parents=True, mode=0o700)
    return root


def new_id() -> str:
    return uuid4().hex
