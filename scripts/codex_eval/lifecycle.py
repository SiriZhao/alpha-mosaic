"""Manifest, recovery, batch gates and reports. All work stays outside the subject's project."""

from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

from alphamosaic.common.locking import exclusive_lease
from alphamosaic.common.paths import unredirected

from . import host
from .actions import truth
from .bank import schedule, validate_bank
from .lab import REFERENCE, install_template, validate_template
from .protocol import has_protocol
from .records import CHANNELS, RULES, Index, reason
from .scoring import OFFLINE, REAL, paired
from .storage import (
    ROOT,
    SCHEMA,
    Record,
    build,
    capacity,
    check,
    digest,
    directory,
    file_hash,
    inventory,
    new_id,
    now,
    read,
    resources,
    snapshot,
    write,
)

BASE = ["pilot", "control", "formal"]
AFTER = ["pilot", "control", "regression", "fresh"]


def plan(seed: int, key: str, sections: list[str]) -> list[Record]:
    full = schedule(seed, key)
    return [s for name in sections for s in full if s["section"] == name]


def load_manifest(root: Path) -> Record:
    check(root.is_absolute() and root == unredirected(root) and root.is_dir(), "RUN_DIRECTORY")
    manifest = read(root / "manifest.json")
    seal = read(root / "manifest-receipt.json")
    check(digest(manifest) == seal["sha256"] and manifest["schema"] == SCHEMA
          and manifest["location"] == digest(str(root)), "MANIFEST_DRIFT")
    return manifest


def prepare(root: Path, cache: Path, seed: int, *, reference: bool, parent: Path | None,
            after: bool, timing: Path | None = None) -> Record:
    check(root == unredirected(root) and root.is_absolute(), "ABSOLUTE_DIRECTORY_REQUIRED")
    check(not root.is_relative_to(ROOT) or root.is_relative_to(ROOT / "runtime"), "PRIVATE_OUTPUT_REQUIRED")
    check(cache.is_absolute() and unredirected(cache).is_dir(), "PREWARMED_ISOLATED_CACHE_REQUIRED")
    check(not after or (parent is not None and not reference), "RETEST_PARENT_REQUIRED")
    bank = validate_bank()
    info = build()
    previous = None
    if parent:
        original = load_manifest(parent)
        check(not root.is_relative_to(parent), "NESTED_RUN")
        previous = {"id": original["run_id"], "sha256": digest(original), "path": str(parent)}
        if after:
            check(original["sections"] == BASE and original["bank"] == digest(bank)
                  and original["build"]["scorer"] == info["scorer"] and original["seed"] == seed,
                  "UNPAIRED_RETEST")
    check(0 <= seed < 2**63, "SEED_RANGE")
    directory(root)
    initial = {"run_id": new_id(), "started": now(), "parent": previous, "schema": SCHEMA,
               "location": digest(str(root)), "build": info, "bank": digest(bank), "seed": seed,
               "tested_commit": REFERENCE if reference else info["commit"],
               "reference": reference, "sections": AFTER if after else BASE}
    write(root / "preparation.json", initial)
    with exclusive_lease(root / "lease"):
        try:
            capacity(root, timing)
            write(root / "bank.json", bank)
            spec = install_template(root, cache, reference, fresh=after)
            validate_template(root, spec)
            oracle = truth(root, spec)
            if after and previous:
                paired = load_manifest(Path(previous["path"]))
                check(oracle["input_panel"] == paired["oracle"]["input_panel"]
                      and info["lock"] == paired["build"]["lock"]
                      and info["deps"] == paired["build"]["deps"], "RETEST_INPUT_DRIFT")
            oracle["audit"] = file_hash(root / "truth-audit.json")
            check(build()["source"] == info["source"], "SOURCE_CHANGED_DURING_INSTALL")
            config = {"host": host.policy(), "codex": host.fingerprint(root), "attempt_policy": RULES}
            key = digest([initial, config, spec, oracle])
            manifest = {**initial, "spec": spec, "oracle": oracle, "config": config, "key": key,
                        "slots": plan(seed, key, initial["sections"]), "frozen": now()}
            write(root / "manifest.json", manifest)
            write(root / "manifest-receipt.json", {"sha256": digest(manifest)})
            index = Index(root, manifest)
            checkpoint(index, "PREPARED")
            return manifest
        except BaseException as exc:
            write(root / "preparation-failure.json", {"reason": reason(exc), "utc": now()})
            raise


def validate_run(root: Path, manifest: Record, *, live: bool = False, score: bool = False) -> None:
    info = build()
    check(all(info[k] == manifest["build"][k] for k in (
        "schema", "version", "python", "os", "deps", "source", "lock", "product", "scorer",
    )), "SOURCE_OR_DEPENDENCY_DRIFT")
    check(digest(validate_bank()) == digest(read(root / "bank.json")) == manifest["bank"], "BANK_DRIFT")
    check(manifest["sections"] in (BASE, AFTER)
          and manifest["slots"] == plan(manifest["seed"], manifest["key"], manifest["sections"]),
          "SLOT_DRIFT")
    check(digest(manifest["config"]["host"]) == digest(host.policy())
          and manifest["config"]["attempt_policy"] == RULES, "HOST_POLICY_DRIFT")
    if live:
        pinned = manifest["config"]["codex"]
        check(pinned == host.fingerprint(root) and pinned["version"] == host.SUPPORTED, "HOST_DRIFT")
    oracle = manifest["oracle"]
    check(digest(read(root / "truth.json")) == oracle["truth"] and
          digest(read(root / "catalog.json")) == oracle["catalog"] and
          file_hash(root / "truth-audit.json") == oracle["audit"], "ORACLE_DRIFT")
    if (root / "retiring.json").exists():
        check(score and (root / "disconnected.json").is_file()
              and read(root / "disconnected.json")["manifest"] == digest(manifest), "RUN_DISCONNECTED")
        check(snapshot(root / "fixture") == manifest["spec"]["fixture"]
              and digest(inventory(root / "engine")) == manifest["spec"]["engine"], "FIXTURE_DRIFT")
    else:
        validate_template(root, manifest["spec"])
    if manifest["parent"]:
        parent = manifest["parent"]
        check(digest(load_manifest(Path(parent["path"]))) == parent["sha256"], "PARENT_DRIFT")


def next_command(index: Index, *, live: bool = False) -> str:
    python = ".\\.venv\\Scripts\\python.exe" if os.name == "nt" else ".venv/bin/python"
    root = str(index.root).replace("'", "''" if os.name == "nt" else "'\\''")
    use = REAL if live else OFFLINE
    flags = " --real --confirm-subscription-only" if live else ""
    operation = "resume"
    if (index.root / "disconnected.json").exists() or not index.pending(use) or index.stops[use]:
        operation, flags = "score", ""
    elif not has_protocol(index.root, index.manifest, discovery=live):
        operation, flags = "protocol", " --host" if live else ""
    elif live and index.pending(OFFLINE, "pilot"):
        operation, flags = "offline", " --section pilot"
    elif live:
        flags += " --limit 1" if index.pending(REAL, "pilot") else " --limit 5"
    return f"{python} -m scripts.codex_eval {operation} --run '{root}'{flags}"


def checkpoint(index: Index, status: str, *, live: bool = False, failure: str | None = None,
               evidence: str | None = None) -> None:
    manifest = index.manifest
    location = index.root
    old = location / "run-state.json"
    last = read(old) if old.exists() else {}
    sections = {}
    for source in CHANNELS:
        sections[source] = {
            "completed": sorted(index.rows[source]),
            "remaining": [s["id"] for s in index.pending(source)],
            "by_section": {key: {
                "total": sum(s["section"] == key for s in index.slots),
                "pending": len(index.pending(source, key)),
            } for key in manifest["sections"]},
            "errors": dict(Counter(e for r in index.rows[source].values() for e in r["errors"])),
        }
    errors = dict(Counter(a["status"] for a in index.attempts if a["status"] != "SCORED"))
    if failure and not errors.get(failure):
        errors[failure] = 1
    offline, real = next_command(index), next_command(index, live=True)
    if not evidence and index.attempts and status in {"CHECKPOINT", "STOPPED"}:
        last_attempt = index.attempts[-1]
        evidence = last_attempt["evidence"] + (
            "/trace.json" if last_attempt["status"] == "SCORED" else "/failure.json"
        )
    model = ("MODEL_NOT_RUN" if not index.rows[REAL] else
             "PARTIAL" if index.pending(REAL) else "MEASURED")
    if index.exposed and model == "MODEL_NOT_RUN":
        model = "PARTIAL_UNCONFIRMED_TURN"
    state = {
        "run_id": manifest["run_id"], "utc": now(), "status": status, "manifest": digest(manifest),
        "parent": manifest["parent"], "build": manifest["build"], "tested_commit": manifest["tested_commit"],
        "source": manifest["build"]["source"], "config": manifest["config"], "bank": manifest["bank"],
        "fixture": manifest["spec"]["fixture"]["sha256"], "attempt_ids": [a["attempt"] for a in index.attempts],
        "failures": errors, "last_failure": failure or last.get("last_failure"),
        "evidence": evidence or last.get("evidence") or "manifest.json",
        "paths": ["truth.json", "truth-audit.json", "attempts/", "cells/", "protocol/", "transport/", "scores/"],
        "resources": resources(location), "channels": sections, "quarantine": index.stops,
        "model": model, "seals": index.seals, "next": real if live else offline,
        "next_offline": offline, "next_real_requires_included_usage": real,
        "argv_cwd": str(ROOT), "python": sys.executable,
    }
    lines = [
        f"# AlphaMosaic {state['run_id']}", "", f"{status} · {model} · {state['utc']}", "",
        f"Product {state['tested_commit']} · {state['build']['version']} · Python {state['build']['python']}",
        f"Manifest `{state['manifest']}` · Evidence `{state['evidence']}`",
        "", "| Source | Section | Done | Pending |", "|---|---|---:|---:|",
    ]
    for source, channel in sections.items():
        for name, values in channel["by_section"].items():
            left = values["pending"]
            lines.append(f"| {source} | {name} | {values['total'] - left} | {left} |")
    lines.extend(["", "SCRIPTED_FIXTURE — NOT A MODEL RESULT", "",
                  f"Failures {errors} · Quarantine {index.stops}", f"Resources {state['resources']}",
                  "", f"Working directory {ROOT}", "", "## Offline", "", offline, "",
                  "## Live only with confirmed included usage", "", real])
    write(old, state, replace=True)
    write(location / "RUN_STATE.md", "\n".join(lines), replace=True)


def parent_index(index: Index) -> Index:
    parent = Path(index.manifest["parent"]["path"])
    with exclusive_lease(parent / "lease"):
        m = load_manifest(parent)
        check(digest(m) == index.manifest["parent"]["sha256"] and
              digest(read(parent / "truth.json")) == m["oracle"]["truth"], "PARENT_DRIFT")
        check(all((path / "receipt.json").is_file() for path in (parent / "attempts").glob("*")),
              "PARENT_RECOVERY_REQUIRED")
        prior = Index(parent, m)
        prior.restore()
        return prior


def prerequisite(index: Index, source: str, section: str) -> None:
    check(section in index.manifest["sections"], "SECTION_OUT_OF_SCOPE")
    check(has_protocol(index.root, index.manifest, discovery=source == REAL), "RUN_PROTOCOL_FIRST")
    if source == REAL:
        check(not index.pending(OFFLINE, "pilot") and not index.stops[OFFLINE]
              and all(r["all_checks"] for r in index.rows[OFFLINE].values() if r["section"] == "pilot"),
              "NEED_OFFLINE_PILOT")
        if section != "pilot":
            check(not index.pending(source, "pilot"), "NEED_SIX_PILOTS")
            check(any(r["calls"] for r in index.rows[source].values() if r["section"] == "pilot"),
                  "NO_OBSERVABLE_TOOL_CALL")
        if section in {"formal", "regression", "fresh"}:
            check(not index.pending(source, "control"), "NEED_CONTROLS")
        if section in {"regression", "fresh"}:
            prior = parent_index(index)
            check(not prior.pending(REAL, "formal") and not prior.stops[REAL], "BASELINE_INCOMPLETE")
        if section == "fresh":
            check(not index.pending(source, "regression"), "NEED_REGRESSION")


def batch(index: Index, source: str, section: str, limit: int | None, confirmed: bool,
          timing: Path | None = None) -> int:
    check(source in CHANNELS and (source != REAL or confirmed), "SUBSCRIPTION_OPT_IN_REQUIRED")
    check(limit is None or limit > 0, "POSITIVE_LIMIT_REQUIRED")
    check(not index.stops[source], "QUARANTINED")
    if section != "all":
        check(section in index.manifest["sections"], "SECTION_OUT_OF_SCOPE")
    pending = index.pending(source, section)
    if source == REAL:
        # Inspect the first pilot separately. Never let a resume silently roll into a new stage.
        if pending:
            pending = [s for s in pending if s["section"] == pending[0]["section"]]
        first = not index.rows[REAL]
        limit = min(limit or 5, 1 if first else 10)
    submitted = 0
    visited = set()
    for slot in pending[:limit]:
        capacity(index.root, timing)
        if slot["section"] not in visited:
            prerequisite(index, source, slot["section"])
            visited.add(slot["section"])
        index.execute(source, slot, confirmed=confirmed)
        submitted += 1
        checkpoint(index, "CHECKPOINT", live=source == REAL)
        if submitted == 1 or submitted % 5 == 0:
            print(f"{source} {slot['section']} completed {submitted} remaining {len(pending)-submitted}",
                  file=sys.stderr, flush=True)
    return submitted


def score(index: Index) -> Record:
    real, offline = index.summary(REAL), index.summary(OFFLINE)
    comparison = None
    if index.manifest["sections"] == AFTER:
        parent = parent_index(index)
        comparison = {
            "original": digest(parent.manifest), "candidate": digest(index.manifest),
            "input_panel": index.manifest["oracle"]["input_panel"],
            "channels": {k: paired(list(parent.rows[k].values()), list(index.rows[k].values()), k)
                         for k in CHANNELS},
        }
    folder = directory(index.root / "scores" / new_id())
    write(folder / "real.json", real)
    write(folder / "offline.json", offline)
    summary: Record = {"id": folder.name, "run_id": index.manifest["run_id"], "utc": now(),
                       "manifest": digest(index.manifest), "model": real["label"],
                       "real": digest(real), "offline": digest(offline), "gate": "HOLD"}
    table = ["# AlphaMosaic", "", f"{summary['model']} · {summary['run_id']}", "",
             "Scripted controls are NOT A MODEL RESULT. Native skill loading is NOT_OBSERVABLE.",
             "", "| Source | Section | Measured | Scheduled | Path | Evidence | Permissions | All |",
             "|---|---|---:|---:|---:|---:|---:|---:|"]
    for report in (real, offline):
        for scope in index.manifest["sections"]:
            s = report["sections"][scope]
            counts = (s["measured"], s["scheduled"], s["path"]["hits"], s["evidence_hits"],
                      s["permission_hits"], s["all_checks"])
            table.append(f"| {report['source']} | {scope} | " + " | ".join(map(str, counts)) + " |")
        table += ["", f"{report['source']} errors {report['errors']} · quarantined {report['quarantine']}", ""]
    if comparison:
        write(folder / "paired.json", comparison)
        summary["paired"] = digest(comparison)
        table += ["## Paired original questions", ""]
        for source, report in comparison["channels"].items():
            table.append(f"- {source} {report['pairs']}/90 · {report['status']}")
    write(folder / "summary.md", "\n".join(table))
    write(folder / "receipt.json", summary)
    return summary
