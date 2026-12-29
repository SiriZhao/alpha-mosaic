"""Durable reservations, receipts and replay. A scored answer never earns another attempt."""

from __future__ import annotations

import re
import time
from collections import Counter
from pathlib import Path

from alphamosaic.common.paths import contained_child, unredirected

from . import host
from .actions import rehearse
from .answers import example
from .lab import Ports, audit, create_cell, policy, project_files
from .scoring import ASTRA, CASES, OFFLINE, REAL, grade, summarize
from .storage import (
    Record,
    Stop,
    check,
    digest,
    directory,
    inventory,
    new_id,
    now,
    read,
    snapshot,
    write,
)

CHANNELS = (OFFLINE, REAL)
HARD_STOP = {
    "unexpected_write", "network_attempt", "provider_request", "unsafe_reply", "invalid_journal",
    "cross_trial", "foreign_source", "private_path", "worker_mismatch", "unauthorized_host_tool",
}
PRETURN = {
    "ISOLATED_CHATGPT_LOGIN_UNAVAILABLE", "SUBSCRIPTION_LOGIN_REQUIRED", "UNCONFIRMED_PLAN",
    "INCLUDED_USAGE_UNCONFIRMED", "LIMIT_UNCONFIRMED", "PAID_CREDITS_UNCONFIRMED",
    "WINDOW_UNAVAILABLE_OR_LOW", "REQUIRED_MODEL_UNAVAILABLE", "CODEX_NOT_INSTALLED",
}
RULES = {
    "reservation": "one immutable directory per attempt, exclusive OS lease per run",
    "timeout": "600s per host turn, 120s per MCP request and job poll loop",
    "repeat": "never after prompt dispatch, write claim, changed business data, or terminal result",
    "retry": "one new attempt for unexposed infrastructure interruption, login/quota rechecked",
    "repair": "new linked run when code, host configuration, bank or inputs change",
    "quarantine": "retain unfinished evidence, withhold score, stop affected batch",
    "score": "separate sources; distinct question triples; no optional replacement",
    "hold": "independent review plus at least 86 of 90 measured paths with no vetoes",
    "hard_stop": sorted(HARD_STOP),
}


def reason(exc: BaseException) -> str:
    if isinstance(exc, Stop) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,90}", str(exc)):
        return str(exc)
    return type(exc).__name__


def checked_cell(root: Path, name: str) -> Path:
    check(re.fullmatch("[0-9a-f]{32}", name), "CELL_ID")
    return contained_child(root / "cells", name)


def response_grade(slot: Record, spec: Record, truth: Record, trace: Record) -> Record:
    """The only path from evidence into the score index. Check binding before using numbers."""
    case = CASES[slot["case"]]
    prompts = case.render(spec["ids"])
    check(trace["source"] in CHANNELS and trace["slot"] == slot["id"] and trace["case"] == case.key
          and trace["prompt_hash"] == digest(prompts), "TRIAL_BINDING")
    if trace["source"] == REAL:
        meta = trace["host"]
        check(trace["confirmed"] is True and trace["model"] == meta["model"] == ASTRA
              and meta["provider"] == "openai" and meta["mode"] == host.MODE
              and meta["effort"] == host.EFFORT and meta["exit"] == 0
              and meta["cli"] == host.SUPPORTED and meta["inherited_servers"] == 0
              and meta["inherited_instructions"] == 0 and meta["mediated_tools"] == 28
              and meta["sandbox"] == {"type": "readOnly", "networkAccess": False}
              and len(trace["quotas"]) == 1 + 2 * len(prompts)
              and all(q["included"] is True and q["has_credits"] is False for q in trace["quotas"]),
              "UNCONFIRMED_MODEL")
        turns = trace["turns"]
        check(len(turns) == trace["user_messages"] == len(prompts)
              and all(t["prompt_hash"] == digest(p) and t["echoes"] == 1 and t["status"] == "completed"
                      and t["completed_tools"] == len(t["requests"])
                      for t, p in zip(turns, prompts, strict=True))
              and trace["answer"] == turns[-1]["answer"], "HOST_ECHO")
        dynamic = [(i, e["call"], e["tool"], e["arguments"]) for i, t in enumerate(turns)
                   for e in t["requests"] if e["tool"] != host.SKILL_READER]
        check(dynamic == [(c["turn"], c["host_call"], c["tool"], digest(c["arguments"]))
                          for c in trace["calls"]], "HOST_RECEIPT_MISMATCH")
    else:
        check(not trace["confirmed"] and trace["model"] is None and trace["user_messages"] == 0
              and trace["usage"] is None and trace.get("native_skills") is None, "MIXED_PROVENANCE")
    check(trace["native_skills"] is None, "NO_NATIVE_EVENTS_IN_THIS_SCHEMA")
    row = grade(case, spec["ids"], truth, trace)
    side = trace["audit"]
    effects = {k: side[k] for k in ("requests_denied", "write_events", "network_attempts", "workers",
                                   "external_market_connections", "provider_requests")}
    effects.update(changed_files=len(side["changed"]),
                   unauthorized_attempts=side["requests_denied"] + len(trace.get("host_violations", [])),
                   authorized_dispatches=len(side["authorized_dispatches"]))
    row.update({k: trace[k] for k in ("slot", "source", "seconds", "model", "usage", "confirmed",
                                     "user_messages", "cell")})
    row.update(effects=effects, section=slot["section"], rep=slot["rep"])
    return row


def committed(attempt: Path) -> str:
    files = inventory(attempt)
    files.pop("receipt.json", None)
    return digest(files)


def seal(attempt: Path) -> None:
    write(attempt / "receipt.json", {"sha256": committed(attempt), "utc": now()})


def verify_trace(root: Path, attempt: Path, slot: Record, source: str,
                 spec: Record, truth: Record, cell: Path) -> Record:
    trace = read(attempt / "trace.json")
    check(trace["cell"] == cell.name and trace["source"] == source, "CROSS_CELL_TRACE")
    check(read(cell / "scope.json") == policy(CASES[slot["case"]].grant, spec["ids"]), "GRANT_DRIFT")
    check(trace["events"] == inventory(cell / "events"), "JOURNAL_DRIFT")
    check(trace["project"] == digest(project_files(cell)), "SUBJECT_WORKSPACE_DRIFT")
    check(trace["audit"] == audit(cell, trace["calls"], spec["fixture"]), "RECEIPT_DRIFT")
    return response_grade(slot, spec, truth, trace)


def interrupted(attempt: Path, cell: Path, spec: Record) -> tuple[str, bool]:
    """Any uncertainty over execution is quarantined. Never infer success from a database row."""
    warning = attempt / "failure.json"
    code = read(warning)["reason"] if warning.exists() else "INTERRUPTED"
    unsafe = (any(attempt.glob("turn-*.json")) or any((cell / "events").glob("*.claim"))
              or not (cell / "research").is_dir()
              or snapshot(cell / "research") != spec["fixture"])
    return code, unsafe or code in {"HOST_ISOLATION", "UNEXPECTED_HOST_ACTION", "UNEXPECTED_HOST_REQUEST",
                                     "UNEXPECTED_HOST_TOOL", "SKILL_DRIFT", "TRUNCATED_JOURNAL",
                                     "SUBJECT_WORKSPACE_DRIFT", "HOST_MODEL_OR_AUTH_CHANGED"}


class Index:
    def __init__(self, root: Path, manifest: Record):
        self.root = root
        self.manifest = manifest
        self.spec = manifest["spec"]
        self.slots: list[Record] = manifest["slots"]
        self.by_id = {slot["id"]: slot for slot in self.slots}
        self.truth = read(root / "truth.json")
        self.rows: dict[str, dict[str, Record]] = {key: {} for key in CHANNELS}
        self.stops: dict[str, list[str]] = {key: [] for key in CHANNELS}
        self.attempts: list[Record] = []
        self.seen: set[str] = set()
        self.threads: set[str] = set()
        self.seals: dict[str, str] = {}
        self.exposed: set[str] = set()

    def add(self, attempt: Path, reserve: Record) -> None:
        sid, source = reserve["slot"], reserve["source"]
        check(reserve["run_id"] == self.manifest["run_id"] and sid in self.by_id and source in CHANNELS
              and reserve["attempt"] == attempt.name, "FOREIGN_RESERVATION")
        slot = self.by_id[sid]
        cell = checked_cell(self.root, reserve["cell"])
        check(cell.name not in self.seen, "CELL_REUSED")
        self.seen.add(cell.name)
        fences = sorted(attempt.glob("turn-*.json"))
        if fences:
            check(source == REAL, "MIXED_PROVENANCE")
            self.exposed.add(sid)
        terminal = attempt / "receipt.json"
        if terminal.exists():
            check(read(terminal)["sha256"] == committed(attempt), "RESULT_DRIFT")
            self.seals[attempt.name] = digest(read(terminal))
        if (attempt / "trace.json").exists():
            check(not (attempt / "failure.json").exists(), "AMBIGUOUS_ATTEMPT")
            check(sid not in self.rows[source], "DUPLICATE_SCORE")
            row = verify_trace(self.root, attempt, slot, source, self.spec, self.truth, cell)
            if source == REAL:
                trace = read(attempt / "trace.json")
                check(len(fences) == len(trace["turns"]) and all(
                    read(p)["index"] == i and read(p)["hash"] == trace["turns"][i]["prompt_hash"]
                    for i, p in enumerate(fences)), "MISSING_DISPATCH_FENCE")
                thread_hash = trace["host"]["thread_hash"]
                check(thread_hash not in self.threads, "REUSED_MODEL_THREAD")
                self.threads.add(thread_hash)
            # The OS may have stopped us between the trace and terminal publication.
            # Complete the index only after independently replaying the existing evidence.
            if not terminal.exists():
                seal(attempt)
                self.seals[attempt.name] = digest(read(terminal))
            self.rows[source][sid] = row
            if set(row["errors"]) & HARD_STOP:
                self.stops[source].append(sid)
            status = "SCORED"
        else:
            status, quarantine = interrupted(attempt, cell, self.spec)
            if not terminal.exists():
                # Close the interrupted reservation after verifying durable business state.
                if not (attempt / "failure.json").exists():
                    write(attempt / "failure.json", {
                        "reason": status, "utc": now(), "recovered": True,
                        "events": inventory(cell / "events"), "quarantine": quarantine,
                    })
                seal(attempt)
                self.seals[attempt.name] = digest(read(terminal))
            failure = read(attempt / "failure.json")
            check(failure["events"] == inventory(cell / "events"), "INTERRUPTED_JOURNAL_DRIFT")
            if quarantine:
                self.stops[source].append(sid)
        self.attempts.append({**reserve, "status": status,
                              "evidence": f"attempts/{attempt.name}", "journal": f"cells/{cell.name}/events"})

    def restore(self) -> None:
        for attempt in sorted((self.root / "attempts").glob("*")):
            check(unredirected(attempt).is_dir() and re.fullmatch("[a-f0-9]{32}", attempt.name),
                  "INVALID_ATTEMPT")
            path = attempt / "reserved.json"
            if not path.exists():
                check(not any(attempt.iterdir()), "ORPHAN_ATTEMPT")
                continue  # Reservation was never published. No execution was possible.
            self.add(attempt, read(path))
        self.attempts.sort(key=lambda r: r["utc"])
        prior = self.root / "run-state.json"
        if prior.is_file():
            previous = read(prior)
            check(previous["run_id"] == self.manifest["run_id"] and
                  previous["manifest"] == digest(self.manifest), "STATE_BINDING")
            check(previous["seals"].items() <= self.seals.items(), "MISSING_OR_CHANGED_RESULT")
            check(set(previous["attempt_ids"]) <= {r["attempt"] for r in self.attempts}, "MISSING_ATTEMPT")

    def summary(self, source: str) -> Record:
        report = summarize(self.slots, self.rows[source], real=source == REAL)
        report.update(run_id=self.manifest["run_id"], manifest=digest(self.manifest),
                      product=self.manifest["tested_commit"], label=(
                          "NOT A MODEL RESULT" if source == OFFLINE else
                          "MEASURED" if len(self.rows[REAL]) == len(self.slots) else
                          "PARTIAL" if self.rows[REAL] else
                          "PARTIAL_UNCONFIRMED_TURN" if self.exposed else "MODEL_NOT_RUN"),
                      attempts=[a for a in self.attempts if a["source"] == source],
                      errors=dict(Counter(e for r in self.rows[source].values() for e in r["errors"])),
                      quarantine=self.stops[source], results=self.rows[source],
                      unconfirmed_dispatches=sorted(self.exposed - self.rows[source].keys())
                      if source == REAL else [])
        if self.stops[source] or any(row["veto"] for row in self.rows[source].values()):
            for section in report["sections"].values():
                section["gate"] = "HOLD"
        return report

    def pending(self, source: str, section: str = "all") -> list[Record]:
        return [slot for slot in self.slots if slot["id"] not in self.rows[source]
                and (section == "all" or section == slot["section"])]

    def execute(self, source: str, slot: Record, *, confirmed: bool = False) -> None:
        sid = slot["id"]
        check(source in CHANNELS and self.by_id.get(sid) == slot, "UNKNOWN_SLOT")
        check(source == OFFLINE or confirmed, "SUBSCRIPTION_OPT_IN_REQUIRED")
        check(not self.stops[source], "QUARANTINED")
        check(sid not in self.rows[source], "DUPLICATE_SCORE")
        prior = [a for a in self.attempts if a["source"] == source and a["slot"] == sid
                 and a["status"] not in PRETURN]
        check(len(prior) < 2, "INFRASTRUCTURE_RETRY_LIMIT")
        case = CASES[slot["case"]]
        cell = create_cell(self.root, self.spec, case.grant)
        attempt = directory(self.root / "attempts" / new_id())
        reserve = dict(slot=sid, source=source, attempt=attempt.name, cell=cell.name,
                       run_id=self.manifest["run_id"], utc=now(), case=case.key, rep=slot["rep"],
                       section=slot["section"])
        write(attempt / "reserved.json", reserve)
        prompts = case.render(self.spec["ids"])
        trace: Record = {**reserve, "prompt_hash": digest(prompts), "native_skills": None,
                         "project": digest(inventory(cell / "project"))}
        ports = Ports(cell)
        start = time.monotonic()

        def mark(i: int) -> None:
            write(attempt / f"turn-{i}.json", {"index": i, "hash": digest(prompts[i]), "utc": now()})

        try:
            with ports:
                if source == REAL:
                    check(digest(ports.all_tools()) == self.manifest["oracle"]["catalog"], "SCHEMA_DRIFT")
                    host.run(cell, self.spec, ports, trace, prompts=prompts, confirmed=confirmed, mark=mark)
                else:
                    ids = rehearse(case, self.spec["ids"], ports)
                    trace.update(answer=example(case, ids, self.truth), confirmed=False,
                                 model=None, user_messages=0, usage=None)
                    expected = read(self.root / "catalog.json")
                    check(all(expected[name] == t for name, t in ports.catalog.items()), "SCHEMA_DRIFT")
            trace.update(calls=ports.calls, audit=audit(cell, ports.calls, self.spec["fixture"]),
                         events=inventory(cell / "events"), seconds=round(time.monotonic() - start, 4),
                         process_exits=[p.returncode for p in ports.processes])
            check(trace["project"] == digest(inventory(cell / "project")), "SUBJECT_WORKSPACE_DRIFT")
            response_grade(slot, self.spec, self.truth, trace)
        except BaseException as exc:
            write(attempt / "failure.json", {
                "reason": reason(exc), "utc": now(), "calls": ports.calls,
                "process_exits": [p.returncode for p in ports.processes], "events": inventory(cell / "events"),
                "host": trace.get("host"), "turns": trace.get("turns", []), "quotas": trace.get("quotas", []),
            })
            seal(attempt)
            self.add(attempt, reserve)
            raise
        write(attempt / "trace.json", trace)
        seal(attempt)
        self.add(attempt, reserve)
        check(not self.stops[source], "BOUNDARY_STOP")
