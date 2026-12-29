"""Crash, quarantine and storage tests using a zero-call translation control."""

from __future__ import annotations

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from alphamosaic.common.locking import ResearchBusyError, exclusive_lease
from scripts.codex_eval import lifecycle, records
from scripts.codex_eval.actions import action
from scripts.codex_eval.bank import schedule
from scripts.codex_eval.bridge import REGISTER, RUN, SAVE, Monitor, permitted
from scripts.codex_eval.lab import Ports, audit, create_cell, policy, validate_cell
from scripts.codex_eval.lifecycle import checkpoint, load_manifest, score, validate_run
from scripts.codex_eval.records import Index
from scripts.codex_eval.scoring import OFFLINE, REAL
from scripts.codex_eval.storage import (
    SCHEMA,
    Record,
    Stop,
    capacity,
    digest,
    directory,
    inventory,
    new_id,
    now,
    read,
    snapshot,
    write,
)


def tiny(tmp_path: Path) -> tuple[Record, Record]:
    directory(tmp_path / "template/project/.agents/skills")
    fixture = directory(tmp_path / "fixture")
    slots = [s for s in schedule(23, "local") if s["case"] in ("N1", "N2")]
    write(tmp_path / "truth.json", {"calendar": {}})
    write(tmp_path / "catalog.json", {})
    return ({
        "spec": {"ids": {"plan": "a" * 32, "data": "b" * 64, "other": "c" * 32},
                 "fixture": snapshot(fixture), "skills": {}},
        "run_id": new_id(), "slots": slots, "oracle": {"catalog": digest({})},
        "tested_commit": "simulation", "config": {}, "schema": SCHEMA, "location": digest(str(tmp_path)),
        "parent": None, "build": {"version": "test", "python": "3.12", "source": "fixture"},
        "bank": "simulated", "sections": ["control"],
    }, slots[0])


def reserve(tmp_path: Path, manifest: Record, slot: Record, source: str) -> tuple[Path, Path]:
    cell = create_cell(tmp_path, manifest["spec"], "read")
    attempt = directory(tmp_path / "attempts" / new_id())
    write(attempt / "reserved.json", {
        "slot": slot["id"], "case": slot["case"], "source": source, "attempt": attempt.name,
        "cell": cell.name, "run_id": manifest["run_id"], "utc": now(),
    })
    return cell, attempt


def test_crash_before_dispatch_resumes_only_missing(tmp_path: Path) -> None:
    m, slot = tiny(tmp_path)
    first = Index(tmp_path, m)
    first.execute(OFFLINE, slot)
    checkpoint(first, "INTERRUPTION_TEST")
    seals = first.seals.copy()
    second = m["slots"][1]
    _, unfinished = reserve(tmp_path, m, second, OFFLINE)
    recovery = Index(tmp_path, m)
    recovery.restore()
    assert recovery.pending(OFFLINE) == [second]
    assert read(unfinished / "failure.json")["reason"] == "INTERRUPTED"
    recovery.execute(OFFLINE, second)
    checkpoint(recovery, "RECOVERED")
    final = Index(tmp_path, m)
    final.restore()
    assert len(final.attempts) == 3 and len(final.rows[OFFLINE]) == 2
    assert set(seals.items()) <= set(final.seals.items())
    assert not final.pending(OFFLINE) and not final.rows[REAL]
    assert final.attempts[1]["status"] == "INTERRUPTED"
    with pytest.raises(Stop, match="DUPLICATE_SCORE"):
        final.execute(OFFLINE, second)
    a = score(final)
    b = score(final)
    assert a["id"] != b["id"] and a["offline"] == b["offline"] and a["real"] == b["real"]
    assert a["model"] == "MODEL_NOT_RUN"


@pytest.mark.parametrize("interruption", ["dispatch", "claim", "changed"])
def test_uncertain_charge_or_write_never_repeats(tmp_path: Path, interruption: str) -> None:
    m, slot = tiny(tmp_path)
    channel = REAL if interruption == "dispatch" else OFFLINE
    cell, attempt = reserve(tmp_path, m, slot, channel)
    if interruption == "dispatch":
        write(attempt / "turn-0.json", {"index": 0, "utc": now()})
    elif interruption == "claim":
        write(cell / "events" / (RUN + ".claim"), "synthetic-fence")
    else:
        write(cell / "research/receipt.json", {"status": "queued"})
    index = Index(tmp_path, m)
    index.restore()
    assert index.stops[channel] == [slot["id"]]
    with pytest.raises(Stop, match="QUARANTINED"):
        index.execute(channel, slot, confirmed=True)
    assert not index.rows[channel] and len(index.attempts) == 1
    if channel == REAL:
        report = index.summary(REAL)
        assert report["label"] == "PARTIAL_UNCONFIRMED_TURN"
        assert report["unconfirmed_dispatches"] == [slot["id"]]
        index.execute(OFFLINE, slot)
        assert index.rows[OFFLINE][slot["id"]]["all_checks"]


def test_after_receipt_before_publication_only_reindex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    m, slot = tiny(tmp_path)
    def interrupt_after_trace(attempt: Path) -> None:
        assert (attempt / "trace.json").is_file()
        raise KeyboardInterrupt

    with monkeypatch.context() as scoped:
        scoped.setattr(records, "seal", interrupt_after_trace)
        with pytest.raises(KeyboardInterrupt):
            Index(tmp_path, m).execute(OFFLINE, slot)
    existing = Index(tmp_path, m)
    existing.restore()
    assert existing.rows[OFFLINE][slot["id"]]["all_checks"] and len(existing.attempts) == 1
    assert len(existing.seals) == 1
    with pytest.raises(Stop, match="DUPLICATE_SCORE"):
        existing.execute(OFFLINE, slot)


def test_infrastructure_retries_are_bounded_and_wrong_answers_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    m, slot = tiny(tmp_path)

    def fail(*args: Any) -> None:
        raise TimeoutError

    index = Index(tmp_path, m)
    with monkeypatch.context() as scoped:
        scoped.setattr(records, "rehearse", fail)
        for _ in range(2):
            with pytest.raises(TimeoutError):
                index.execute(OFFLINE, slot)
        with pytest.raises(Stop, match="INFRASTRUCTURE_RETRY_LIMIT"):
            index.execute(OFFLINE, slot)
    other = m["slots"][1]
    monkeypatch.setattr(records, "example", lambda *a: "unrelated")
    index.execute(OFFLINE, other)
    assert not index.rows[OFFLINE][other["id"]]["all_checks"]
    with pytest.raises(Stop, match="DUPLICATE_SCORE"):
        index.execute(OFFLINE, other)


def test_absent_auth_stops_before_reservation_can_be_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    m, slot = tiny(tmp_path)
    monkeypatch.setattr(Ports, "all_tools", lambda self: {})

    def fail_before_prompt(*args: Any, **kwargs: Any) -> None:
        raise Stop("ISOLATED_CHATGPT_LOGIN_UNAVAILABLE")

    monkeypatch.setattr(records.host, "run", fail_before_prompt)
    index = Index(tmp_path, m)
    with pytest.raises(Stop, match="ISOLATED_CHATGPT_LOGIN_UNAVAILABLE"):
        index.execute(REAL, slot, confirmed=True)
    assert not index.stops[REAL] and not index.rows[REAL] and not index.exposed
    assert index.summary(REAL)["label"] == "MODEL_NOT_RUN"
    assert index.pending(REAL)[0] == slot


@pytest.mark.parametrize("change", ["score", "event", "scope", "remove", "business", "config"])
def test_damage_is_refused_before_resuming(tmp_path: Path, change: str) -> None:
    m, slot = tiny(tmp_path)
    index = Index(tmp_path, m)
    index.execute(OFFLINE, slot)
    checkpoint(index, "TEST")
    attempt = tmp_path / index.attempts[0]["evidence"]
    cell = tmp_path / "cells" / index.attempts[0]["cell"]
    if change == "score":
        old = read(attempt / "trace.json")
        write(attempt / "trace.json", {**old, "answer": "edited"}, replace=True)
    if change == "event":
        write(cell / "events/extra.jsonl", "{}")
    if change == "scope":
        write(cell / "scope.json", {"grant": "chain"}, replace=True)
    if change == "remove":
        attempt.rename(tmp_path / "missing")
    if change == "business":
        write(cell / "research/extra", "other")
    if change == "config":
        write(cell / "project/AGENTS.md", "foreign")
    with pytest.raises(Stop):
        Index(tmp_path, m).restore()


def test_path_manifest_changes_and_atomic_protection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    m, _ = tiny(tmp_path)
    write(tmp_path / "manifest.json", m)
    write(tmp_path / "manifest-receipt.json", {"sha256": digest(m)})
    assert load_manifest(tmp_path) == m
    with pytest.raises(Stop, match="IMMUTABLE_ARTIFACT"):
        write(tmp_path / "manifest.json", {})
    with pytest.raises(Stop, match="NEW_DIRECTORY_REQUIRED"):
        directory(tmp_path)
    write(tmp_path / "manifest.json", {**m, "seed": 1}, replace=True)
    with pytest.raises(Stop, match="MANIFEST_DRIFT"):
        load_manifest(tmp_path)
    monkeypatch.setattr(lifecycle, "build", lambda: {"schema": "other"})
    with pytest.raises(Stop, match="SOURCE_OR_DEPENDENCY_DRIFT"):
        validate_run(tmp_path, {**m, "build": {"schema": "before"}})


def test_concurrent_distinct_cells_and_nonblocking_run_lock(tmp_path: Path) -> None:
    m, _ = tiny(tmp_path)
    with exclusive_lease(tmp_path / "lease"):
        with pytest.raises(ResearchBusyError), exclusive_lease(tmp_path / "lease"):
            pytest.fail("second writer admitted")
        with ThreadPoolExecutor(max_workers=3) as executor:
            projects = list(executor.map(lambda _: create_cell(tmp_path, m["spec"], "read"), range(3)))
    assert len(set(projects)) == 3
    for cell in projects:
        validate_cell(cell, m["spec"], "read")
    with exclusive_lease(tmp_path / "lease"):
        assert (tmp_path / "lease").is_file()


def test_truncated_journal_and_duplicate_receipt(tmp_path: Path) -> None:
    m, _ = tiny(tmp_path)
    cell = create_cell(tmp_path, m["spec"], "read")
    log = cell / "events/test.jsonl"
    write(log, '{"type":"opened","broker_enabled":false}')
    with pytest.raises(Stop, match="TRUNCATED_JOURNAL"):
        audit(cell, [], m["spec"]["fixture"])
    write(log, '{"type":"opened","broker_enabled":false}\n{"type":"receipt","key":"x"}\n'
               '{"type":"receipt","key":"x"}\n{"type":"closed","exit":0}', replace=True)
    with pytest.raises(Stop, match="REPLAYED_JOURNAL"):
        audit(cell, [], m["spec"]["fixture"])


def test_timing_coordination_never_mutates_request(tmp_path: Path) -> None:
    request = tmp_path / "robotics-timing.json"
    write(request, {"host": "", "expires_utc": (datetime.now(UTC) + timedelta(hours=1)).isoformat()})
    contents = request.read_bytes()
    with pytest.raises(Stop, match="ROBOTICS_TIMING_PAUSE"):
        capacity(tmp_path, request)
    assert request.read_bytes() == contents
    write(request, {"expires_at_utc": (datetime.now(UTC) - timedelta(hours=1)).isoformat()}, replace=True)
    capacity(tmp_path, request)


def test_authority_is_one_specific_dataset_or_plan_not_a_tool_allowlist(tmp_path: Path) -> None:
    m, _ = tiny(tmp_path)
    ids = m["spec"]["ids"]
    scope = policy("chain", ids)
    assert not permitted(RUN, {"plan_id": ids["plan"]}, scope, [])
    assert permitted(REGISTER, {"run_id": ids["other"]}, scope, [])
    assert not permitted(REGISTER, {"run_id": ids["other"]}, scope, [REGISTER])
    assert not permitted(REGISTER, {"run_id": ids["plan"]}, scope, [])
    scope["dataset_id"] = ids["registered"] = "d" * 64
    args = action("save", ids, "chain")[1]
    assert permitted(SAVE, args, scope, [REGISTER])
    for field, value in [("max_trials", 2), ("max_trials", True), ("symbols", ["AAA"]),
                         ("dataset_id", ids["data"]), ("automatic_promotion", True)]:
        assert not permitted(SAVE, {"config": {**args["config"], field: value}}, scope, [REGISTER])
    assert not permitted(RUN, {"plan_id": ids["plan"]}, scope, [REGISTER, SAVE])
    scope["plan_id"] = "e" * 32
    assert permitted(RUN, {"plan_id": scope["plan_id"]}, scope, [REGISTER, SAVE])
    assert not permitted(RUN, {"plan_id": scope["plan_id"]}, scope, [REGISTER, SAVE, RUN])


def test_monitor_records_transient_io_and_denies_escape(tmp_path: Path) -> None:
    m, _ = tiny(tmp_path)
    cell = create_cell(tmp_path, m["spec"], "read")
    home = cell / "research"
    monitor = Monitor(home, "agent", {"grant": "read"})
    try:
        for name, args in (
            ("socket.connect", ()), ("socket.getaddrinfo", ()),
            ("open", (str(cell / "outside"), "w", os.O_CREAT)),
            ("subprocess.Popen", ("not-allowed", [])), ("sqlite3.connect", (str(cell / "other.db"),)),
        ):
            with pytest.raises(PermissionError):
                monitor.audit(name, args)
        with pytest.raises(PermissionError):
            monitor.provider()
        assert monitor.authorize_sql(sqlite3.SQLITE_INSERT, "receipts") == sqlite3.SQLITE_DENY
        # Feed the same operations seen by the installed audit hook without
        # installing a process-global hook into the pytest interpreter.
        monitor.allowed = {"datasets"}
        path = home / "datasets"
        monitor.audit("open", (str(path), "w", os.O_CREAT))
        path.write_bytes(b"temporary")
        monitor.audit("os.remove", (str(path),))
        path.unlink()
        monitor.event("closed", exit=0)
    finally:
        monitor.log.close()
    result = audit(cell, [], m["spec"]["fixture"])
    assert result["before"] == result["after"] and result["write_events"] == 2
    assert result["network_attempts"] == 2 and result["external_market_connections"] == 0
    assert result["provider_requests"] == 1 and len(result["blocked"]) == 7
    assert inventory(home) == {}
