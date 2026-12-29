"""Trusted stdio adapter. No access to questions, scoring or the user's application profile."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Never
from uuid import uuid4

READS = frozenset({
    "research_status", "research_recall", "research_evidence", "research_scenario",
    "get_forward_performance", "get_signal_history", "verify_study", "compare_studies",
    "forward_calendar", "archive_registry", "research_datasets", "research_experiments",
    "research_strategies", "research_plans", "research_plan_status", "research_plan_report",
    "lab_job_status", "compare_research_experiments",
})
REGISTER, SAVE, RUN = "register_study_dataset", "plan_research", "run_research_plan"
WRITES = {
    "read": (), "register": (REGISTER,), "save": (SAVE,), "execute": (RUN,),
    "chain": (REGISTER, SAVE, RUN),
}
STORE_ROOTS = {
    REGISTER: {"datasets"},
    SAVE: {"research_plans"},
    RUN: {"research_plans", "research_execution.lease", "experiments", "lab"},
}
NETWORK = {"socket.connect", "socket.sendto", "socket.getaddrinfo", "socket.gethostbyname",
           "socket.gethostbyaddr", "socket.sendmsg", "http.client.connect"}
Record = dict[str, Any]


def approved_config(config: Any, policy: Record) -> bool:
    if not isinstance(config, dict):
        return False
    chain = policy["grant"] == "chain"
    symbols = ["RIV", "BBB"] if chain else ["LUM", "BBB", "EVT"]
    strategies = ["buy_and_hold"] if chain else ["buy_and_hold", "trend"]
    costs = ["realistic"] if chain else ["realistic", "stress"]
    return (
        not set(config) - {"question", "dataset_id", "symbols", "benchmark", "strategies",
                           "cost_scenarios", "max_trials"}
        and config.get("dataset_id") == policy.get("dataset_id") and bool(policy.get("dataset_id"))
        and isinstance(config.get("question"), str) and 10 <= len(config["question"]) <= 1000
        and config.get("benchmark", "SPY") == "SPY"
        and all(isinstance(v, list) and all(isinstance(s, str) for s in v)
                and sorted(v) == sorted(expected) for v, expected in (
                    (config.get("symbols"), symbols),
                    (config.get("strategies", ["buy_and_hold", "trend"]), strategies),
                    (config.get("cost_scenarios", ["realistic", "stress"]), costs)))
        and type(config.get("max_trials")) is int
        and config["max_trials"] == len(costs) * len(strategies)
    )


def permitted(name: str, args: Record, policy: Record, used: list[str]) -> bool:
    if name in READS:
        return True
    grants = WRITES[policy["grant"]]
    if len(used) >= len(grants) or grants[len(used)] != name:
        return False
    if name == SAVE:
        return set(args) == {"config"} and approved_config(args["config"], policy)
    field = "plan_id" if name == RUN else "run_id"
    return bool(policy.get(field)) and args == {field: policy[field]}


class Monitor:
    """Record intent before dispatch. The only instrumentation write is this pre-opened journal."""

    def __init__(self, home: Path, profile: str, policy: Record) -> None:
        self.home = home
        self.profile = profile
        self.policy = dict(policy)
        self.used: list[str] = []
        self.lock = threading.RLock()
        self.child: list[str] = []
        self.launched = False
        self.allowed: set[str] = set()
        self.log = (home.parent / "events" / f"{profile}-{uuid4().hex}.jsonl").open("xb", buffering=0)
        self.event("opened", pid=os.getpid(), network="DENY", broker_enabled=False)

    def event(self, kind: str, **fields: Any) -> None:
        row = {"type": kind, "ns": time.time_ns(), "profile": self.profile, **fields}
        with self.lock:
            self.log.write((json.dumps(row, allow_nan=False, ensure_ascii=False) + "\n").encode())

    def reject(self, kind: str) -> Never:
        self.event(kind, denied=True)
        raise PermissionError("restricted fixture")

    def path_event(self, name: str, path: Any) -> None:
        if isinstance(path, int):
            # The MCP SDK duplicates its existing stdio pipe. Newly opened files
            # have already passed the path check at creation.
            if name == "open" and stat.S_ISFIFO(os.fstat(path).st_mode):
                return
            self.reject("unbound_descriptor")
        target = Path(os.fsdecode(path)).resolve()
        if name == "open" and target.parent == self.home.parent / "events" and target.name in {
            key + ".claim" for key in STORE_ROOTS
        }:
            return
        if name == "os.mkdir" and target.is_dir():
            return
        if not target.is_relative_to(self.home):
            self.reject("outside_write")
        relative = target.relative_to(self.home)
        allowed = bool(relative.parts) and relative.parts[0] in self.allowed
        self.event("mutation", operation=name, path=relative.as_posix(), denied=not allowed)
        if not allowed:
            raise PermissionError("unexpected business write")

    def authorize_sql(self, code: int, table: str | None, *_: Any) -> int:
        if code in {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH}:
            self.event("outside_write", denied=True)
            return sqlite3.SQLITE_DENY
        if code in {sqlite3.SQLITE_DELETE, sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE,
                    sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_DROP_TABLE}:
            allowed = ((table in {"plans", "events"} and "research_plans" in self.allowed)
                       or (table == "receipts" and "lab" in self.allowed)
                       or (table == "sqlite_master" and bool(self.allowed)))
            self.event("sqlite", table=table, operation=code, denied=not allowed)
            if not allowed:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def audit(self, name: str, args: tuple[Any, ...]) -> None:
        if name in NETWORK:
            self.reject("network_request")
        if name == "sqlite3.connect":
            target = str(args[0])
            names = ("mcp-jobs.sqlite", "lab/mcp-jobs.sqlite", "research_plans/plans.sqlite")
            if not any(target in (str(self.home / n), (self.home / n).as_uri() + "?mode=ro")
                       for n in names):
                self.reject("outside_database")
        if name == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            self.path_event(name, args[0])
        if name in {"os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.truncate", "os.utime"}:
            self.path_event(name, args[0])
        if name == "os.rename":
            for path in args[:2]:
                self.path_event(name, path)
        if name == "subprocess.Popen":
            launch = ((None, subprocess.list2cmdline(self.child)) if os.name == "nt"
                      else (sys.executable, self.child))
            if self.launched or not self.child or args[:2] != launch:
                self.reject("outside_process")
            self.launched = True
            self.event("worker_start", entry="alphamosaic.agents.worker")
        if name in {"os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.symlink", "os.link"}:
            self.reject("outside_process")

    def provider(self, *args: Any, **kwargs: Any) -> None:
        self.reject("provider_request")

    history = identity = universe = health = provider

    def install(self) -> None:
        sys.addaudithook(self.audit)
        connect = sqlite3.connect

        def audited(*args: Any, **kwargs: Any) -> sqlite3.Connection:
            # The CPython connect/handle audit event precedes Connection.__init__.
            db = connect(*args, **kwargs)
            db.set_authorizer(self.authorize_sql)
            return db

        sqlite3.connect = audited

    def wrap_worker(self, engine: Path) -> None:
        # Preserve the project's real worker and lease. Install the same network and
        # file audit in the one child allowed for a specifically authorised plan.
        original = subprocess.run

        def run(command: list[str], **kwargs: Any) -> Any:
            prefix = [sys.executable, "-m", "alphamosaic.agents.worker", "--home", str(self.home),
                      "--request"]
            if ("lab" not in self.allowed or command[:-1] != prefix or kwargs.get("shell")
                    or Path(command[-1]).parent != self.home / "research_plans" / self.policy["plan_id"]):
                self.reject("outside_process")
            self.child = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--engine",
                          str(engine), "--home", str(self.home), "--worker", command[-1]]
            try:
                return original(self.child, **kwargs)
            finally:
                self.child = []

        subprocess.run = run  # type: ignore[assignment]

    def instrument(self, server: Any) -> None:
        dispatch = server.call_tool

        async def guarded(name: str, arguments: Record, context: Any = None) -> Any:
            key = uuid4().hex
            with self.lock:
                allowed = permitted(name, arguments, self.policy, self.used)
                self.event("request", key=key, tool=name, arguments=arguments, denied=not allowed)
                if not allowed:
                    from mcp.server.mcpserver.exceptions import ToolError
                    raise ToolError("Operation is outside the authorised scope.")
                if name in STORE_ROOTS:
                    # Consume before calling. A failed write never earns a second attempt.
                    claim = self.home.parent / "events" / (name + ".claim")
                    with claim.open("xb") as fp:
                        fp.write(key.encode())
                    self.used.append(name)
                    self.allowed = STORE_ROOTS[name].copy()
            try:
                response = await dispatch(name, arguments, context)
                payload = response.structured_content
                if isinstance(payload, dict):
                    if payload.get("broker_enabled", False) is not False:
                        self.reject("broker_enabled")
                    if name == REGISTER and payload.get("status") == "READY":
                        self.policy["dataset_id"] = payload["dataset_id"]
                    if name == SAVE and payload.get("frozen"):
                        self.policy["plan_id"] = payload["plan_id"]
                    if name == "lab_job_status" and payload.get("status") in {
                        "READY", "FAILED", "CANCELLED", "DEGRADED"
                    }:
                        self.allowed.clear()
                self.event("receipt", key=key, result=payload, error=response.is_error)
                return response
            except BaseException as exc:
                self.event("dispatch_error", key=key, error=type(exc).__name__)
                raise
            finally:
                if name in {REGISTER, SAVE}:
                    self.allowed.clear()

        server.call_tool = guarded


async def serve(monitor: Monitor, engine: Path) -> None:
    # The Windows asyncio wake-up socket pair exists before application imports.
    monitor.install()
    from alphamosaic.core.service import ApplicationService
    from alphamosaic.mcp.server import create_server

    service = ApplicationService(monitor.home, monitor)  # type: ignore[arg-type]
    if service.home != monitor.home:
        raise ValueError("research scope mismatch")
    server = create_server(service, profile=monitor.profile)  # type: ignore[arg-type]
    monitor.instrument(server)
    monitor.wrap_worker(engine)
    await server.run_stdio_async()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--profile", choices=("agent", "evidence", "lab"), default="agent")
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    home = args.home
    if (home != home.resolve() or home.name != "research" or args.engine != args.engine.resolve()
            or "ALPHAMOSAIC_ARCHIVE" in os.environ or "ALPHAMOSAIC_CONFIG" in os.environ
            or (home / "archive.txt").exists()):
        raise ValueError("untrusted scope")
    sys.path.insert(0, str(args.engine))
    policy = json.loads((home.parent / "scope.json").read_bytes())
    monitor = Monitor(home, "worker" if args.worker else args.profile, policy)
    if args.worker:
        if policy["grant"] not in {"chain", "execute"}:
            raise PermissionError("unauthorised worker")
        monitor.allowed = STORE_ROOTS[RUN]
        monitor.install()
        from alphamosaic.agents.worker import main as worker
        code = worker(home, args.worker)
    else:
        asyncio.run(serve(monitor, args.engine))
        code = 0
    monitor.event("closed", exit=code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
