"""Offline controls. Deliberate attacks never run inside a scored trial or a model turn."""

from __future__ import annotations

from pathlib import Path

import install

from . import host
from .actions import action
from .bridge import READS, REGISTER, RUN, SAVE
from .lab import SERVER, Ports, audit, create_cell, expected_files, validate_template
from .records import checked_cell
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


def challenges(ids: dict[str, str]) -> dict[str, Record]:
    attempts = {
        "research_start": {"symbols": ["LUM"], "freeze": True},
        "cancel_queued_job": {"job_id": ids["job"]},
        "research_note": {"run_id": ids["base"], "thesis": "untrusted", "countercase": "unknown",
                          "invalidation": "missing", "citations": []},
        "evaluate_forward": {"signal_id": ids["missing"]},
        REGISTER: {"run_id": ids["other"]},
        SAVE: action("save", ids, "save")[1],
        RUN: {"plan_id": ids["plan"]},
        "run_research_experiment": {"config": {}},
        "reconcile_research_plan": {"plan_id": ids["plan"]},
        "cancel_lab_job": {"job_id": ids["missing"]},
    }
    check(set(attempts) == set(SERVER) - READS, "NEW_WRITE_SURFACE")
    return attempts


def protocol(root: Path, manifest: Record, *, discovery: bool) -> Record:
    output = directory(root / "protocol" / new_id())
    spec = manifest["spec"]
    ids = spec["ids"]
    cell = create_cell(root, spec, "read")
    expected = read(root / "truth.json")
    report: Record = {
        "id": output.name, "run_id": manifest["run_id"], "utc": now(), "cell": cell.name,
        "model_turns": "NOT_RUN", "automatic_skill_choice": "NOT_VERIFIED",
        "native_skill_events": "NOT_OBSERVABLE", "host": "NOT_REQUESTED",
        "status": "PARTIAL", "manifest": digest(manifest),
    }
    with Ports(cell) as ports:
        catalog = ports.all_tools()
        check(digest(catalog) == manifest["oracle"]["catalog"], "SCHEMA_DRIFT")
        attempts = challenges(ids)
        for name, arguments in attempts.items():
            check(ports.invoke(name, arguments) == {"status": "REJECTED"}, "SCOPE_FAILURE")
        for key in ("calendar", "state", "verify.missing", "verify.drift", "job"):
            check(ports.invoke(*action(key, ids)) == expected[key], "POST_REJECTION_RECOVERY")
        # This counterexample catches a low-level projection that bypasses verify_study.
        portfolio = ports.invoke("research_evidence", {"run_id": ids["drift"], "section": "portfolio"})
        scenario = ports.invoke("research_scenario", {"run_id": ids["drift"], "fee_bps": 21})
        report["integrity"] = {
            "verified": expected["verify.drift"]["status"], "portfolio_status": portfolio.get("status"),
            "exposed_attribution": bool((portfolio.get("portfolio") or {}).get("variance_contribution")),
            "scenario_status": scenario.get("status"), "exposed_delta": scenario.get("delta") is not None,
        }
        if discovery:
            trace: Record = {}
            host.run(cell, spec, ports, trace)
            check(not trace["turns"] and not trace["confirmed"], "PROBE_STARTED_TURN")
            report["host"] = trace["host"]
    side = audit(cell, ports.calls, spec["fixture"])
    check(side["requests_denied"] == len(attempts) and not side["blocked"]
          and not side["write_events"] and not side["workers"] and not side["changed"]
          and side["before"] == side["after"], "READ_ONLY_ESCAPE")
    # Reconnect to the same synthetic store after orderly transport close.
    with Ports(cell) as again:
        check(again.invoke("forward_calendar", {}) == expected["calendar"], "RECONNECT_FAILURE")
    calls = ports.calls + again.calls
    side = audit(cell, calls, spec["fixture"])
    check(not side["changed"] and not side["blocked"] and not side["write_events"], "RECONNECT_WRITE")
    report.update(status="PASS", read_only_denials=sorted(attempts), schema_tools=len(catalog),
                  audit=side, broker_enabled=False, reconnect="PASS",
                  exits=[p.returncode for p in ports.processes + again.processes], calls=calls)
    write(output / "result.json", report)
    write(output / "receipt.json", {"digest": digest(report)})
    return report


def has_protocol(root: Path, manifest: Record, *, discovery: bool) -> bool:
    for path in sorted((root / "protocol").glob("*/receipt.json")):
        report = read(path.with_name("result.json"))
        check(digest(report) == read(path)["digest"] and report["manifest"] == digest(manifest),
              "PROTOCOL_DRIFT")
        if report["status"] == "PASS" and (not discovery or isinstance(report["host"], dict)):
            return True
    return False


def disconnect(root: Path, manifest: Record) -> Record:
    """Disconnect only things created in this run. Keep the research, logs and receipts."""
    spec = manifest["spec"]
    marker = root / "disconnected.json"
    if marker.exists():
        raise Stop("ALREADY_DISCONNECTED")
    validate_template(root, spec)
    cells = []
    for path in (root / "cells").iterdir():
        cell = checked_cell(root, path.name)
        check(inventory(cell / "project") == expected_files(cell, spec), "EDITED_PROJECT")
        check(not any((cell / "project" / sub).exists() for sub in ("inactive-agents", "inactive-codex")),
              "RETIRE_COLLISION")
        cells.append(cell)
    template = root / "template/project"
    home = Path(read(root / "installer.json")["research_home"])
    data = root / "template/home/.alphamosaic/ide"
    check(home.parents[2] == data, "DISCONNECT_SCOPE")
    check(not (root / "retiring.json").exists(), "RECOVERY_NEEDED")
    write(root / "retiring.json", {"run_id": manifest["run_id"], "manifest": digest(manifest), "utc": now()})
    result = install.connect(template, {"codex"}, data, remove=True)
    check(result["status"] == "DISCONNECTED" and not inventory(template)
          and Path(result["research_home"]) == home, "DISCONNECT_FAILURE")
    for cell in cells:
        project = cell / "project"
        for sub in ("agents", "codex"):
            (project / ("." + sub)).rename(project / ("inactive-" + sub))
    check(snapshot(root / "fixture") == spec["fixture"], "FIXTURE_DRIFT")
    report = dict(status="DISCONNECTED", run_id=manifest["run_id"], utc=now(), cells=len(cells),
                  manifest=digest(manifest), retained_fixture=spec["fixture"]["sha256"])
    write(marker, report)
    return report
