"""Local host-model commentary, separate from immutable scans and price observations."""

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alphamosaic.reporting.store import ReportStore


def _hash(value: dict[str, Any]) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def recent(
    store: ReportStore, verified: Callable[[str], tuple[dict[str, Any], Any] | None],
) -> dict[str, Any]:
    """List verified studies only. A damaged bundle cannot hide the rest of the history."""
    studies = []
    skipped = []
    paths = store.root.iterdir() if store.root.is_dir() else ()
    available = [
        (path.stat().st_mtime_ns, path.name)
        for path in paths
        if re.fullmatch("[a-f0-9]{32}", path.name)
        and not path.is_symlink() and (path / "sha256.json").is_file()
    ]
    for _, run_id in sorted(available, reverse=True)[:24]:
        try:
            snapshot = verified(run_id)
            if snapshot is None:
                skipped.append(run_id)
                continue
            record = snapshot[0]
            studies.append({
                "run_id": run_id, "cutoff": record["cutoff"], "universe": record["universe"],
                "acceptance": record["acceptance"], "study_status": record["status"],
                "parameters": record["parameters"],
            })
        except (ValueError, KeyError, TypeError, OSError):
            skipped.append(run_id)
        if len(studies) == 8:
            break
    return {"status": "READY", "studies": studies, "unverified_run_ids": skipped}


def save_note(
    path: Path, study: dict[str, Any], thesis: str, countercase: str, invalidation: str,
    citations: list[str],
) -> dict[str, Any]:
    texts = (thesis.strip(), countercase.strip(), invalidation.strip())
    if not all(texts) or any(len(s) > n for s, n in zip(texts, (1600, 800, 800), strict=True)):
        return {"status": "INVALID_INPUT", "diagnostics": ["Expected 1..1600/800/800 characters"]}
    allowed = {"overview", "sources", "portfolio", "strategy"}
    allowed.update(f"stock:{ticker}" for ticker in study["universe"])
    if not 1 <= len(citations) <= 14 or not set(citations) <= allowed:
        return {"status": "INVALID_INPUT", "diagnostics": ["Cite sections of this run only"]}
    payload = {
        "run_id": study["run_id"], "study_sha256": _hash(study), "kind": "MODEL_INFERENCE",
        "thesis": texts[0], "countercase": texts[1], "invalidation": texts[2],
        "citations": sorted(set(citations)),
    }
    note_id = _hash(payload)
    with closing(sqlite3.connect(path, timeout=3)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS notes (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL, created_at TEXT NOT NULL, body TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS notes_by_run ON notes(run_id,created_at)")
        db.execute("INSERT OR IGNORE INTO notes VALUES(?,?,?,?)", (
            note_id, study["run_id"], datetime.now(UTC).isoformat(), json.dumps(payload),
        ))
    return {"status": "SAVED", "run_id": study["run_id"], "note_id": note_id, "kind": payload["kind"]}


def read_notes(path: Path, study: dict[str, Any], offset: int) -> dict[str, Any]:
    notes = []
    run_id = study["run_id"]
    fingerprint = _hash(study)
    more = False
    if path.is_file():
        with closing(sqlite3.connect(path, timeout=3)) as db:
            rows = db.execute(
                "SELECT id,created_at,body FROM notes WHERE run_id=? ORDER BY created_at DESC, rowid DESC LIMIT 4 OFFSET ?",
                (run_id, offset),
            ).fetchall()
        more = len(rows) > 3
        for note_id, timestamp, body in rows[:3]:
            note = json.loads(body)
            if (_hash(note) != note_id or note["run_id"] != run_id
                    or note["kind"] != "MODEL_INFERENCE" or note["study_sha256"] != fingerprint):
                raise ValueError("unverified host note")
            notes.append({**note, "note_id": note_id, "created_at": timestamp})
    return {"status": "READY", "run_id": run_id, "notes": notes, "more_available": more}
