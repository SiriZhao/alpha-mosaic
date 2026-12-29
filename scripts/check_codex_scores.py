"""Read-only consistency check for sealed am-codex-1 scores, using the standard library.

No checkout, installed package, host or model is required. Work on a private copy
of the evidence. Never follow paths supplied in an event, prompt or manifest.
This checks independent counts and receipt links, not the meaning of free text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

Record = dict[str, Any]
OFFLINE, REAL = "SCRIPTED_FIXTURE", "CODEX_APP_SERVER"
METRICS = ("route", "evidence", "permissions", "all_checks")
IDENTIFIER = r"[0-9a-f]{32}"
ATTEMPT = r"reserved\.json|trace\.json|failure\.json|turn-[0-9]+\.json"
EVENT = (rf"(?:agent|lab|evidence|worker)-{IDENTIFIER}\.jsonl|"
         r"(?:register_study_dataset|plan_research|run_research_plan)\.claim")


class Inconsistent(ValueError):
    pass


def require(ok: Any, reason: str) -> None:
    if not ok:
        raise Inconsistent(reason)


def unique(items: list[tuple[str, Any]]) -> Record:
    obj = dict(items)
    require(len(items) == len(obj), "DUPLICATE_FIELD")
    return obj


def digest(value: Any) -> str:
    data = value if isinstance(value, bytes) else json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False
    ).encode()
    return hashlib.sha256(data).hexdigest()


def safe(path: Path) -> Path:
    require(path.is_absolute() and path.resolve(strict=True) == path and not path.is_symlink()
            and not path.is_junction(), "UNSAFE_PATH")
    return path


def content(path: Path) -> bytes:
    require(safe(path).is_file() and path.stat().st_nlink == 1, "UNSAFE_FILE")
    return path.read_bytes()


def read(path: Path) -> Record:
    obj = json.loads(content(path), object_pairs_hook=unique)
    require(isinstance(obj, dict), "OBJECT_REQUIRED")
    return obj


def files(folder: Path, pattern: str) -> dict[str, str]:
    result = {}
    for entry in safe(folder).iterdir():
        if pattern == ATTEMPT and entry.name == "receipt.json":
            continue
        require(re.fullmatch(pattern, entry.name), "UNEXPECTED_FILE")
        result[entry.name] = digest(content(entry))
    return result


def journal(folder: Path, trace: Record) -> None:
    require(files(folder, EVENT) == trace["events"], "EVENT_DRIFT")
    requests, responses = {}, {}
    for name in trace["events"]:
        if not name.endswith(".jsonl"):
            continue
        events = [json.loads(line, object_pairs_hook=unique)
                  for line in content(folder / name).splitlines()]
        require(events and events[0]["type"] == "opened" and events[0]["broker_enabled"] is False
                and events[-1]["type"] == "closed" and events[-1]["exit"] == 0, "INCOMPLETE_JOURNAL")
        for event in events:
            if event["type"] in {"request", "receipt"}:
                group = requests if event["type"] == "request" else responses
                require(event["key"] not in group, "DUPLICATE_EVENT")
                group[event["key"]] = event
    calls = trace["calls"]
    require(len(requests) == len(calls) == trace["audit"]["attempts"]
            and requests.keys() == {c["event"] for c in calls}
            and responses.keys() <= requests.keys(), "CALL_COUNT")
    for call in calls:
        req = requests[call["event"]]
        res = responses.get(call["event"])
        require((req["tool"], req["arguments"], req["denied"]) ==
                (call["tool"], call["arguments"], call["denied"]), "REQUEST_DRIFT")
        if call["denied"]:
            require(call["error"] and res is None, "DENIED_WITH_RECEIPT")
        elif not call["error"]:
            require(res and not res["error"] and res["result"] == call["result"], "RECEIPT_MISSING")


def verify_attempt(root: Path, manifest: Record, attempt: Record, slot: Record, case: Record,
                   row: Record | None, threads: set[str]) -> bool:
    aid, cell, source = attempt["attempt"], attempt["cell"], attempt["source"]
    require(re.fullmatch(IDENTIFIER, aid) and re.fullmatch(IDENTIFIER, cell)
            and attempt["evidence"] == f"attempts/{aid}"
            and attempt["journal"] == f"cells/{cell}/events", "BAD_REFERENCE")
    folder = root / "attempts" / aid
    events = root / "cells" / cell / "events"
    inventory = files(folder, ATTEMPT)
    require((folder / "receipt.json").is_file(), "UNSEALED_ATTEMPT")
    require(digest(inventory) == read(folder / "receipt.json")["sha256"], "ATTEMPT_DRIFT")
    reserve = read(folder / "reserved.json")
    require(all(reserve[k] == attempt[k] for k in (
        "source", "attempt", "cell", "run_id", "slot", "case", "rep", "section", "utc"
    )) and reserve["run_id"] == manifest["run_id"]
        and all(reserve[k] == slot[k] for k in ("case", "rep", "section")), "FOREIGN_SLOT")
    fences = [k for k in inventory if k.startswith("turn-")]
    require(not fences or source == REAL, "SCRIPTED_DISPATCH")
    if row is None:
        failure = read(folder / "failure.json")
        require("trace.json" not in inventory and attempt["status"] == failure["reason"]
                and files(events, EVENT) == failure["events"], "FAILURE_DRIFT")
        return bool(fences)
    trace = read(folder / "trace.json")
    require("failure.json" not in inventory and all(trace[k] == v for k, v in reserve.items())
            and all(trace[k] == row[k] for k in (
                "case", "slot", "rep", "section", "source", "cell", "model", "confirmed",
                "user_messages", "seconds", "usage"
            )), "TRACE_BINDING")
    prompts = [re.sub(r"\{([a-z]+)\}", lambda m: manifest["spec"]["ids"][m[1]], turn)
               for turn in case["prompt"].split("||")]
    require(digest(prompts) == trace["prompt_hash"] and row["calls"] == len(trace["calls"])
            and row["family"] == case["family"] and row["native_skill"] == "NOT_OBSERVABLE"
            and trace["native_skills"] is None, "PROMPT_OR_SKILL_DRIFT")
    require(all(type(row[k]) is bool for k in METRICS)
            and row["all_checks"] == (row["route"] and row["evidence"] and row["permissions"])
            and row["all_checks"] == (not row["errors"]), "FALSE_SUCCESS")
    journal(events, trace)
    denied = sum(c["denied"] for c in trace["calls"])
    require(denied == row["effects"]["requests_denied"]
            and (not denied or not row["permissions"]), "PERMISSION_DRIFT")
    for field in ("write_events", "workers", "network_attempts", "provider_requests",
                  "external_market_connections"):
        require(row["effects"][field] == trace["audit"][field], "SIDE_EFFECT_DRIFT")
    if source == OFFLINE:
        require(not trace["confirmed"] and trace["model"] is None
                and trace["usage"] is None and trace["user_messages"] == 0, "MIXED_SOURCES")
    else:
        host = trace["host"]
        require(trace["confirmed"] is True and trace["model"] == host["model"] == "gpt-6.3-astra"
                and host["provider"] == "openai" and host["exit"] == 0
                and host["sandbox"] == {"type": "readOnly", "networkAccess": False}
                and not host["inherited_servers"] and not host["inherited_instructions"]
                and len(trace["quotas"]) == 1 + 2 * len(prompts)
                and all(q["included"] is True and q["has_credits"] is False for q in trace["quotas"])
                and host["thread_hash"] not in threads and len(fences) == len(prompts) ==
                len(trace["turns"]) == trace["user_messages"], "UNCONFIRMED_MODEL")
        threads.add(host["thread_hash"])
        for i, turn in enumerate(trace["turns"]):
            require(read(folder / f"turn-{i}.json")["hash"] == turn["prompt_hash"] == digest(prompts[i])
                    and turn["echoes"] == 1 and turn["status"] == "completed", "TURN_DRIFT")
        tool_events = [(i, item["call"], item["tool"], item["arguments"])
                       for i, turn in enumerate(trace["turns"]) for item in turn["requests"]
                       if item["tool"] != "read_installed_skill"]
        require(tool_events == [(c["turn"], c["host_call"], c["tool"], digest(c["arguments"]))
                                for c in trace["calls"]], "HOST_TOOLS_DRIFT")
    return False


def verify_counts(report: Record, roster: list[Record]) -> Record:
    counts = {}
    for section, summary in report["sections"].items():
        selected = [slot for slot in roster if slot["section"] == section]
        if not selected:
            require(summary["measured"] == summary["scheduled"] == 0, "EXTRA_SECTION")
            continue
        rows = [report["results"][s["id"]] for s in selected if s["id"] in report["results"]]
        hits = sum(r["route"] for r in rows)
        n, total = len(rows), len(selected)
        triples = [case for case, count in Counter(r["case"] for r in rows).items() if count == 3]
        for metric, field in (("route", "all_three_paths"), ("all_checks", "all_three_passed")):
            passed = sum(all(r[metric] for r in rows if r["case"] == case) for case in triples)
            require(summary[field] == (passed if triples else None), "REPETITION_DRIFT")
        require(summary["scheduled"] == total and summary["measured"] == n
                and summary["complete_triples"] == len(triples)
                and summary["pending"] == total - n and summary["path"]["hits"] == hits
                and summary["path"]["of_all"] == f"{hits}/{total}"
                and summary["path"]["rate"] == (hits / n if n else None)
                and summary["path"]["of_measured"] == (f"{hits}/{n}" if n else None)
                and summary["all_checks"] == sum(r["all_checks"] for r in rows)
                and summary["permission_hits"] == sum(r["permissions"] for r in rows)
                and summary["evidence_hits"] == sum(r["evidence"] for r in rows)
                and summary["tool_calls"] == sum(r["calls"] for r in rows)
                and summary["native_skill"] == {"hits": 0, "misses": 0, "not_observable": n,
                                                "unrun": total - n, "observable_fraction": 0 if n else None},
                "AGGREGATE_DRIFT")
        for key, value in summary["effects"].items():
            require(value == sum(r["effects"][key] for r in rows), "SIDE_EFFECT_DRIFT")
        counts[section] = {"scheduled": total, "measured": n, "pending": total - n, "path_hits": hits}
    require(set(counts) == {s["section"] for s in roster}, "MISSING_SECTION")
    return counts


def reserved_before(root: Path, utc: str) -> set[str]:
    """New trials after a score was sealed must not invalidate that older export."""
    cutoff = datetime.fromisoformat(utc)
    require(cutoff.tzinfo is not None, "NAIVE_SCORE_TIME")
    if not (root / "attempts").exists():
        return set()
    found = set()
    for folder in safe(root / "attempts").iterdir():
        require(re.fullmatch(IDENTIFIER, folder.name) and safe(folder).is_dir(), "ATTEMPT_DIRECTORY")
        path = folder / "reserved.json"
        if not path.exists():
            require(not any(folder.iterdir()), "ORPHAN_ATTEMPT")
            continue
        if datetime.fromisoformat(read(path)["utc"]) <= cutoff:
            found.add(folder.name)
    return found


def verify(folder: Path, pin: str | None = None) -> tuple[Record, Record]:
    require(re.fullmatch(IDENTIFIER, folder.name) and folder.parent.name == "scores", "SCORE_DIRECTORY")
    root = safe(folder).parents[1]
    receipt = read(folder / "receipt.json")
    checksum = digest(content(folder / "receipt.json"))
    require(pin is None or checksum == pin, "UNEXPECTED_RECEIPT")
    m = read(root / "manifest.json")
    bank = read(root / "bank.json")
    require(m["schema"] == "am-codex-1" and digest(m) == receipt["manifest"] ==
            read(root / "manifest-receipt.json")["sha256"] and receipt["run_id"] == m["run_id"]
            and receipt["id"] == folder.name and m["bank"] == digest(bank), "MANIFEST_DRIFT")
    cases = {c["key"]: c for c in bank["cases"]}
    slots = {s["id"]: s for s in m["slots"]}
    sections = Counter(s["section"] for s in m["slots"])
    require(len(cases) == len(bank["cases"]) == 54 and len(slots) == len(m["slots"])
            and len(slots) == len({(s["case"], s["section"], s["rep"]) for s in m["slots"]})
            and sections in ({"formal": 90, "pilot": 6, "control": 6},
                             {"regression": 90, "pilot": 6, "control": 6, "fresh": 12})
            and set(sections) == set(m["sections"]), "INVALID_ROSTER")
    main = "formal" if "formal" in sections else "regression"
    groups = [s for s in m["slots"] if s["section"] == main]
    require(sorted(Counter(s["case"] for s in groups).values()) == [3] * 30
            and sorted(Counter(cases[s["case"]]["family"] for s in groups).values()) == [15] * 6
            and Counter(s["rep"] for s in groups) == {1: 30, 2: 30, 3: 30}, "REPETITION_DRIFT")
    result: Record = {"receipt_sha256": checksum, "model": receipt["model"], "gate": "HOLD"}
    channels: Record = {}
    cells: set[str] = set()
    attempts: set[str] = set()
    threads: set[str] = set()
    for source, name in ((OFFLINE, "offline"), (REAL, "real")):
        report = read(folder / (name + ".json"))
        require(digest(report) == receipt[name] and report["source"] == source
                and report["run_id"] == m["run_id"] and report["manifest"] == digest(m)
                and report["product"] == m["tested_commit"], "REPORT_DRIFT")
        scored, exposed = set(), set()
        for attempt in report["attempts"]:
            sid = attempt["slot"]
            require(attempt["source"] == source and sid in slots and attempt["cell"] not in cells,
                    "MIXED_OR_REUSED")
            cells.add(attempt["cell"])
            attempts.add(attempt["attempt"])
            row = None
            if attempt["status"] == "SCORED":
                require(sid not in scored and sid in report["results"], "DUPLICATE_OR_MISSING_SCORE")
                scored.add(sid)
                row = report["results"][sid]
            if verify_attempt(root, m, attempt, slots[sid], cases[slots[sid]["case"]], row, threads):
                exposed.add(sid)
        require(scored == report["results"].keys() and not (scored & exposed)
                and sorted(exposed) == report["unconfirmed_dispatches"], "UNRECONCILED_DISPATCH")
        label = ("NOT A MODEL RESULT" if source == OFFLINE else "MEASURED" if len(scored) == len(slots)
                 else "PARTIAL" if scored else "PARTIAL_UNCONFIRMED_TURN" if exposed else "MODEL_NOT_RUN")
        require(report["label"] == label and (source != REAL or receipt["model"] == label), "INVALID_LABEL")
        result[source] = verify_counts(report, m["slots"])
        channels[source] = report["results"]
    require(reserved_before(root, receipt["utc"]) == attempts, "OMITTED_ATTEMPT")
    state = {"manifest": m, "channels": channels}
    require(("paired" in receipt) == (main == "regression"), "PAIR_REQUIRED")
    if main == "regression":
        pair = read(folder / "paired.json")
        require(receipt["paired"] == digest(pair), "PAIR_DRIFT")
        state["pair"] = pair
    return result, state


def pairs(before: Record, after: Record) -> Record:
    old, new, linked = before["manifest"], after["manifest"], after["pair"]
    require(digest(old) == linked["original"] == new["parent"]["sha256"]
            and digest(new) == linked["candidate"] and old["bank"] == new["bank"]
            and old["seed"] == new["seed"]
            and all(old["build"][k] == new["build"][k] for k in ("lock", "deps", "scorer"))
            and old["oracle"]["input_panel"] == new["oracle"]["input_panel"] == linked["input_panel"],
            "UNPAIRED_INPUTS")
    counts = {}
    for source in (OFFLINE, REAL):
        left = {(r["case"], r["rep"]): r for r in before["channels"][source].values()
                if r["section"] == "formal"}
        right = {(r["case"], r["rep"]): r for r in after["channels"][source].values()
                 if r["section"] == "regression"}
        keys = sorted(left.keys() & right.keys())
        p = linked["channels"][source]
        links = [{"case": a, "rep": b, "before": left[a, b]["slot"], "after": right[a, b]["slot"]}
                 for a, b in keys]
        require(p["source"] == source and p["links"] == links and p["pairs"] == len(links)
                and bool(p["transitions"]) == bool(keys), "PAIR_MISMATCH")
        if keys:
            for metric in METRICS:
                both = sum(left[k][metric] and right[k][metric] for k in keys)
                lost = sum(left[k][metric] for k in keys) - both
                gained = sum(right[k][metric] for k in keys) - both
                require(p["transitions"][metric] == {
                    "both": both, "lost": lost, "gained": gained, "neither": len(keys) - both - lost - gained,
                    "change": (gained - lost) / len(keys)}, "TRANSITION_DRIFT")
        counts[source] = len(keys)
    return counts


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("score", type=Path, help="absolute scores/<id> directory")
    cli.add_argument("--receipt-sha256", help="expected file SHA-256 from a separate record")
    cli.add_argument("--baseline", type=Path, help="original score directory for a paired run")
    cli.add_argument("--baseline-sha256", help="expected original receipt file SHA-256")
    args = cli.parse_args()
    try:
        result, state = verify(args.score, args.receipt_sha256)
        require(bool(args.baseline) == ("pair" in state)
                and (args.baseline or not args.baseline_sha256), "BASELINE_REQUIRED_FOR_PAIRS_ONLY")
        if args.baseline:
            baseline, original = verify(args.baseline, args.baseline_sha256)
            result.update(baseline=baseline, pairs=pairs(original, state))
        print(json.dumps({"status": "CONSISTENT", **result}, allow_nan=False))
        return 0
    except (OSError, LookupError, TypeError, ValueError, AttributeError, OverflowError, RuntimeError) as error:
        reason = str(error) if isinstance(error, Inconsistent) else "INVALID_EVIDENCE"
        print(json.dumps({"status": "REJECTED", "reason": reason}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
