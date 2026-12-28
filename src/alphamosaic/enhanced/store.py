"""Verified archive experiments. No arbitrary paths enter the MCP interface."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from alphamosaic.common.locking import publish_snapshot
from alphamosaic.enhanced.experiment import ALL, FOCUS, fingerprint, load, paired, sha, trial, write
from alphamosaic.enhanced.reference import PROTOCOL_ID
from alphamosaic.enhanced.report import render, scenario

Record = dict[str, Any]

TRIAL_FILES = {
    "paths.parquet",
    "cases.json",
    "daily.csv",
    "positions.csv.gz",
    "trades.csv.gz",
    "targets.csv.gz",
    "orders.csv.gz",
    "pnl.csv.gz",
    "misses.csv.gz",
}
REPORT_FILES = {
    "result.json",
    "index.html",
    "checkpoints.json",
    "gates.json",
    "returns.csv.gz",
    "annual.csv",
    "scenarios.csv",
    "registry.json",
    "scorecard.json",
    "data_coverage.json",
    "decision_inputs.parquet",
    "coverage.csv",
    "inference.json",
    "summary.csv",
    "rolling.csv",
    "windows.csv",
    "factor_regression.json",
}
FULL_FILES = {"outer.json", "outer_daily.csv.gz", "predictability.csv", "signals.csv"}


def archive_path(home: Path) -> Path | None:
    location = os.environ.get("ALPHAMOSAIC_ARCHIVE")
    marker = home / "archive.txt"
    if (
        not location
        and marker.is_file()
        and not marker.is_symlink()
        and marker.stat().st_size < 4096
    ):
        location = marker.read_text("utf-8-sig").strip()
    if not location:
        return None
    root = Path(location)
    if not root.is_absolute() or location.startswith(("//", "\\\\")):
        raise ValueError("ALPHAMOSAIC_ARCHIVE requires an absolute local directory")
    return root.resolve()


def _atomic(path: Path, data: Record) -> None:
    temp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        write(temp, data)
        publish_snapshot(temp, path)
    except BaseException:
        with suppress(OSError):
            temp.unlink(missing_ok=True)
        raise


def _inside(folder: Path, name: str) -> Path:
    path = folder / name
    if (
        not path.resolve().is_relative_to(folder.resolve())
        or path.is_symlink()
        or path.is_junction()
    ):
        raise ValueError("Outside the research directory")
    return path


def _verified(folder: Path, manifest: str, required: set[str]) -> None:
    path = _inside(folder, manifest)
    if not path.is_file() or path.stat().st_size > 128000:
        raise ValueError("Incomplete or missing checksums")
    files = json.loads(path.read_bytes())
    if not isinstance(files, dict) or not required.issubset(files) or not files:
        raise ValueError("Incomplete checksum set")
    for name, digest in files.items():
        if (
            not re.fullmatch(r"[\w.-]+", name)
            or name in {".", ".."}
            or sha(_inside(folder, name)) != digest
        ):
            raise ValueError(f"Integrity check failed: {name}")


def _now() -> str:
    return datetime.now(UTC).isoformat()


class InterruptedRun(Exception):
    pass


class Experiments:
    def __init__(self, home: Path):
        self.home = home
        self.root = _inside(home, "archive-studies")

    def directory(self, run_id: str) -> Path:
        if not re.fullmatch("[0-9a-f]{32}", run_id):
            raise ValueError("Invalid archive run ID")
        return _inside(self.root, run_id)

    @contextmanager
    def _lease(self) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(_inside(self.root, "writer.sqlite"), timeout=0.1)) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                raise ValueError(
                    "Archive study already running. Check progress before retrying."
                ) from exc
            yield

    def list(self) -> list[Record]:
        if not self.root.is_dir():
            return []
        rows = []
        for item in self.root.iterdir():
            if not re.fullmatch("[0-9a-f]{32}", item.name):
                continue
            try:
                path = _inside(self.directory(item.name), "progress.json")
                record = json.loads(path.read_bytes())
                rows.append(
                    {k: record.get(k) for k in ("status", "updated", "step", "full")}
                    | {"run_id": item.name}
                )
            except (OSError, ValueError, AttributeError):
                rows.append({"run_id": item.name, "status": "CORRUPT", "updated": ""})
        rows.sort(key=lambda r: str(r["updated"]), reverse=True)
        if rows and any(r["status"] == "RUNNING" for r in rows):
            try:
                with self._lease():
                    for row in rows:
                        if row["status"] == "RUNNING":
                            row["status"] = "INTERRUPTED"
                            if _inside(self.directory(row["run_id"]), "sha256.json").is_file():
                                try:
                                    self.read(row["run_id"])
                                    row.update(
                                        status="READY", step="Verified after interrupted shutdown"
                                    )
                                except (OSError, ValueError, KeyError, TypeError):
                                    row["status"] = "CORRUPT"
            except ValueError:
                pass
        return rows[:40]

    def cancel(self, run_id: str) -> Record:
        folder = self.directory(run_id)
        if json.loads(_inside(folder, "progress.json").read_bytes())["status"] != "RUNNING":
            return {"status": "NOT_RUNNING", "run_id": run_id}
        _inside(folder, "cancel.request").touch()
        return {"status": "CANCEL_REQUESTED", "run_id": run_id}

    def execute(
        self,
        full: bool = False,
        resume: str | None = None,
        progress: Callable[[str], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> Record:
        data = archive_path(self.home)
        if data is None or not data.is_dir():
            raise ValueError(
                "Set ALPHAMOSAIC_ARCHIVE to the verified LocalData directory and reconnect. No sample substituted."
            )
        if self.root.resolve().is_relative_to(data):
            raise ValueError("Keep the archive read-only. Choose a separate research home.")
        with self._lease():
            folder = self.directory(resume or uuid4().hex)
            parameters = {"schema": 1, "full": full, "code": fingerprint(), "protocol": PROTOCOL_ID}
            if resume:
                if _inside(folder, "sha256.json").exists():
                    raise ValueError("Completed studies are immutable. Open the report.")
                if json.loads(_inside(folder, "parameters.json").read_bytes()) != parameters:
                    raise ValueError("Engine or mode changed. Start a new study.")
                # Preserve the previous incomplete output before a resumed summary is written.
                for name in REPORT_FILES | FULL_FILES:
                    pending = _inside(folder, name)
                    if pending.exists():
                        if not pending.is_file():
                            raise ValueError("Unexpected archive entry")
                        pending.rename(folder / f"incomplete-{name}-{uuid4().hex}.past")
                token = _inside(folder, "cancel.request")
                if token.exists():
                    token.rename(folder / f"cancel-{uuid4().hex}.past")
            else:
                folder.mkdir()
                write(folder / "parameters.json", parameters)
            run_id = folder.name

            def check() -> None:
                if (folder / "cancel.request").exists() or (cancelled and cancelled()):
                    raise InterruptedRun

            def notify(message: str, status: str = "RUNNING") -> None:
                _atomic(
                    folder / "progress.json",
                    {
                        "run_id": run_id,
                        "updated": _now(),
                        "step": message,
                        "status": status,
                        "full": full,
                    },
                )
                if progress:
                    progress(message)
                if status == "RUNNING":
                    check()

            try:
                notify("Verifying historical inputs")
                cache = _inside(self.home, "archive-cache")
                m = load(data, cache, notify)
                names = ALL if full else FOCUS
                for index, name in enumerate(names):
                    path = _inside(folder, name)
                    if path.is_dir():
                        if _inside(path, "complete.json").is_file():
                            _verified(path, "complete.json", TRIAL_FILES)
                            notify(f"{index + 1}/{len(names)} {name} verified")
                            continue
                        path.rename(folder / f"incomplete-{name}-{uuid4().hex}")
                    trial(
                        m,
                        path,
                        name,
                        lambda s, index=index: notify(f"{index + 1}/{len(names)} {s}"),
                        check,
                        full=full,
                    )
                result = paired(m, folder, names, full, data, notify)
                if result["code"] != parameters["code"]:
                    raise ValueError("Engine changed during calculation. Start a new study.")
                notify("Writing verified reports")
                write(folder / "result.json", result)
                render(folder, result)
                write(
                    folder / "checkpoints.json",
                    {n: sha(folder / n / "complete.json") for n in names},
                )
                expected = REPORT_FILES | {"parameters.json"} | (FULL_FILES if full else set())
                files = {name: sha(_inside(folder, name)) for name in sorted(expected)}
                _atomic(folder / "sha256.json", files)
                notify("HISTORICAL_RECONSTRUCTED", "READY")
                return self.receipt(result)
            except InterruptedRun:
                notify("Resume with the same run ID and mode", "CANCELLED")
                return {
                    "run_id": run_id,
                    "status": "CANCELLED",
                    "diagnostics": ["Cancelled by request"],
                }
            except BaseException as exc:
                # A persistent sharing violation must not mask the first failure.
                with suppress(OSError):
                    notify(f"{type(exc).__name__}: {str(exc)[:300]}", "FAILED")
                raise

    def receipt(self, result: Record) -> Record:
        folder = self.directory(result["run_id"])
        return {
            k: result[k]
            for k in (
                "status",
                "acceptance",
                "run_id",
                "cutoff",
                "full",
                "primary",
                "representative",
                "alpha",
                "FORWARD",
                "broker_enabled",
            )
        } | {
            "report": str(folder / "index.html"),
            "report_uri": (folder / "index.html").resolve().as_uri(),
            "input_digest": result["data"].get("experiment_input_sha256", result["data"]["digest"]),
            "benchmark": result["benchmark"],
            "evidence_refs": [
                "result.json",
                "registry.json",
                "gates.json",
                "annual.csv",
                "scenarios.csv",
                "data_coverage.json",
                "scorecard.json",
            ],
        }

    def read(self, run_id: str, *, audit: bool = False) -> Record:
        folder = self.directory(run_id)
        params = json.loads(_inside(folder, "parameters.json").read_bytes())
        if (
            not isinstance(params, dict)
            or params.get("schema") != 1
            or type(params.get("full")) is not bool
        ):
            raise ValueError("Incomplete or unsupported archive parameters")
        required = REPORT_FILES | {"parameters.json"} | (FULL_FILES if params["full"] else set())
        _verified(folder, "sha256.json", required)
        result = json.loads((folder / "result.json").read_bytes())
        if result.get("report_schema") != 1:
            raise ValueError(
                "Unsupported archive report schema. Use the matching version or make a new study."
            )
        checkpoints = json.loads((folder / "checkpoints.json").read_bytes())
        if (
            result["run_id"] != run_id
            or result["protocol"] != PROTOCOL_ID
            or params.get("protocol") != PROTOCOL_ID
            or params.get("code") != result["code"]
            or result["full"] is not params["full"]
        ):
            raise ValueError("Run ID or protocol mismatch")
        for n in ALL if result["full"] else FOCUS:
            entry = _inside(folder, n)
            if sha(_inside(entry, "complete.json")) != checkpoints[n]:
                raise ValueError("Trial receipt changed")
            if audit:
                _verified(entry, "complete.json", TRIAL_FILES)
        return result

    def project(
        self,
        run_id: str,
        name: str | None = None,
        bp: float = 15.0,
        drop: bool = False,
        chart: bool = False,
    ) -> Record:
        result = self.read(run_id)
        name = name or str(result["representative"])
        allowed = ALL if result["full"] else FOCUS
        if name not in allowed or bp not in (0, 15, 20, 30, 50) or (drop and bp not in (15, 30)):
            raise ValueError(
                "Choose a saved rule and 0/15/20/30/50 bp. Exclusions support 15/30 bp."
            )
        folder = self.directory(run_id)
        peers = list(
            dict.fromkeys(
                [
                    name,
                    "filing_strength",
                    "filing_strength_buffer",
                    "core_quality",
                    "earnings_core",
                    "SPY_BUY",
                ]
            )
        )
        peers = [rule for rule in peers if rule in result["metrics"]]
        for rule in peers:
            _verified(
                _inside(folder, rule), "complete.json", {"paths.parquet", "cases.json", "daily.csv"}
            )
        return {**self.receipt(result), **scenario(folder, result, peers, int(bp), drop, chart)}
