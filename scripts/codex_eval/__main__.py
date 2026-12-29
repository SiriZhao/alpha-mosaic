"""Development CLI. No command sends a prompt without both explicit live switches."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from alphamosaic.common.locking import ResearchBusyError, exclusive_lease

from . import host
from .bank import validate_bank
from .lifecycle import AFTER, BASE, batch, checkpoint, load_manifest, prepare, score, validate_run
from .loopback import transport
from .protocol import disconnect, protocol
from .records import Index, reason
from .scoring import OFFLINE, REAL
from .storage import ROOT, Record, Stop, build, capacity, check, digest, resources

STAGES = sorted(set(BASE + AFTER))


def arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    sub.add_parser("doctor", help="inspect development environment and bank without model access")
    init = sub.add_parser("prepare", help="new private experiment directory, offline installer only")
    init.add_argument("--out", type=Path, required=True)
    init.add_argument("--cache", type=Path, required=True, help="prewarmed isolated uv cache")
    init.add_argument("--seed", type=int, default=20261229)
    init.add_argument("--reference", action="store_true", help="install the archived 0.8.0 reference commit")
    init.add_argument("--parent", type=Path, help="prior private run to link, never modify")
    init.add_argument("--after", action="store_true", help="paired regression plus fresh cases")
    init.add_argument("--timing", type=Path)
    for operation in ["protocol", "transport", "offline", "resume", "score", "disconnect", *STAGES]:
        command = sub.add_parser(operation)
        command.add_argument("--run", required=True, type=Path, help="absolute private directory from prepare")
        if operation == "protocol":
            command.add_argument("--host", action="store_true", help="also start a no-turn isolated test thread")
        if operation in {"offline", "resume"}:
            command.add_argument("--section", choices=["all", *STAGES], default="all")
        if operation in {"offline", "resume", *STAGES}:
            command.add_argument("--limit", type=int)
            command.add_argument("--timing", type=Path, help="optional shared robotics-timing.json")
        if operation in {"resume", *STAGES}:
            command.add_argument("--real", action="store_true")
            command.add_argument("--confirm-subscription-only", action="store_true")
    return parser.parse_args(argv)


def invoke(args: argparse.Namespace) -> Record:
    op = args.operation
    live = bool(getattr(args, "real", False))
    confirmed = bool(getattr(args, "confirm_subscription_only", False))
    check(live == confirmed and (op not in STAGES or live), "SUBSCRIPTION_OPT_IN_REQUIRED")
    if op == "doctor":
        bank = validate_bank()
        return {"build": build(), "resources": resources(ROOT), "bank": digest(bank),
                "cases": len(bank["cases"]), "public_files": bank["public_files_checked"],
                "codex_installed": bool(shutil.which("codex")), "uv_installed": bool(shutil.which("uv")),
                "required_host": host.policy(), "model_turns": "NOT_RUN"}
    if op == "prepare":
        m = prepare(args.out, args.cache, args.seed, reference=args.reference, parent=args.parent,
                    after=args.after, timing=args.timing)
        return {"run": str(args.out), "run_id": m["run_id"], "manifest": digest(m),
                "slots": len(m["slots"]), "sections": m["sections"], "reads": m["oracle"]["reads"],
                "tested_commit": m["tested_commit"], "model": "MODEL_NOT_RUN"}
    root = args.run
    load_manifest(root)  # Refuse unrelated directories before opening a lease file.
    with exclusive_lease(root / "lease"):
        manifest = load_manifest(root)
        validate_run(root, manifest, live=live, score=op == "score")
        index = Index(root, manifest)
        index.restore()
        evidence = None
        try:
            if op == "protocol":
                capacity(root)
                report = protocol(root, manifest, discovery=args.host)
                evidence = "protocol/" + report["id"] + "/result.json"
                result = {k: report[k] for k in (
                    "status", "schema_tools", "read_only_denials", "integrity", "reconnect",
                    "model_turns", "automatic_skill_choice", "host", "broker_enabled",
                )}
            elif op == "transport":
                capacity(root)
                report = transport(root, manifest)
                evidence = "transport/" + report["id"] + "/result.json"
                result = {k: report[k] for k in ("source", "label", "wire_responses", "exit",
                                                "model_turns", "synthetic_user_echoes", "status")}
            elif op == "score":
                result = score(index)
                evidence = "scores/" + result["id"] + "/summary.md"
            elif op == "disconnect":
                result = disconnect(root, manifest)
                evidence = "disconnected.json"
            else:
                source = REAL if live else OFFLINE
                section = op if op in STAGES else args.section
                count = batch(index, source, section, args.limit, confirmed, args.timing)
                result = {"source": source, "new": count, "completed": len(index.rows[source]),
                          "pending": len(index.pending(source)), "scored_failures": sum(
                              not r["all_checks"] for r in index.rows[source].values()
                          )}
                if count:
                    evidence = index.attempts[-1]["evidence"] + "/trace.json"
            checkpoint(index, op.upper(), live=live, evidence=evidence)
        except BaseException as exc:
            checkpoint(index, "STOPPED", live=live, failure=reason(exc))
            raise
        return {**result, "run_id": manifest["run_id"], "state": str(root / "run-state.json"),
                "evidence": evidence, "measured_model_slots": len(index.rows[REAL])}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    try:
        result = invoke(arguments(argv))
        code = 0
    except KeyboardInterrupt:
        result, code = {"status": "INTERRUPTED"}, 130
    except ResearchBusyError:
        result, code = {"status": "BUSY"}, 3
    except Stop as exc:
        result, code = {"status": "STOPPED", "reason": reason(exc)}, 3
    except Exception as exc:
        # Host RPC details can contain account fields. Emit type and source line only.
        frame = exc.__traceback__
        while frame and frame.tb_next:
            frame = frame.tb_next
        at = f"{os.path.basename(frame.tb_frame.f_code.co_filename)}:{frame.tb_lineno}" if frame else None
        result, code = {"status": "INFRASTRUCTURE_ERROR", "reason": reason(exc), "at": at}, 1
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
