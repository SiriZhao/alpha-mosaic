"""Pack or check a PRIVATE, script-only AlphaMosaic audit copy. No model or project import.

Use python -m scripts.export_codex_scores. Keep separate pins and the original
run. The original sealed metadata can include local paths. Never publish it.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import stat
import tempfile
import zipfile
import zlib
from pathlib import Path

from scripts import check_codex_scores as audit
from scripts.check_codex_scores import Record, content, digest, read, require, safe

VERSION = "am-private-audit-1"
MAX_FILE = 8 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_COUNT = 4096
ID = audit.IDENTIFIER
MEMBER = re.compile(
    rf"(?:initial|candidate)/(?:manifest(?:-receipt)?\.json|bank\.json|"
    rf"scores/{ID}/(?:offline|real|receipt|paired)\.json|"
    rf"attempts/{ID}/(?:reserved|receipt|failure|trace)\.json|"
    rf"cells/{ID}/events/(?:{audit.EVENT})?)|index\.json|check_codex_scores\.py|README\.md"
)
# An extra guard on already allowlisted artifacts. This is not a general redactor.
SENSITIVE = re.compile(
    rb"\b(?:github_pat_|gh[pousr]_|sk-(?:proj-|svcacct-)?)[\w-]{20,}|"
    rb"Bearer\s+[\w.=/-]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY|AKIA[0-9A-Z]{16}|"
    rb'"(?:authorization|(?:refresh|access|id)_token|auth_token|cookie|password|email|'
    rb'api[_-]?key|client_secret|private_key)"\s*:\s*"[^"]+|https?://[^/ \r\n]+:[^/ \r\n]+@',
    re.IGNORECASE,
)
NOTICE = (
    "# Private AlphaMosaic audit copy\n\n"
    "**MODEL_NOT_RUN** · **NOT A MODEL RESULT** · **HOLD**\n\n"
    "Keep this archive private. Its sealed metadata may contain local paths. "
    "It contains scripted evidence and may include failed preflights before dispatch. "
    "It cannot resume a trial. Retain the original private research directories.\n\n"
    "Check the archive against the separately recorded SHA-256 before extracting. "
    "Keep empty events directories. The index lists the score folders and receipt hashes. "
    "Use a trusted copy of check_codex_scores.py and Python 3.12 to check the extracted scores. "
    "Pass absolute directories. For a pair, pass the candidate and then --baseline with the initial "
    "score. Supply --receipt-sha256 and, for a pair, --baseline-sha256 from independent records.\n"
).encode()
Payload = dict[str, bytes]


def accepted(key: str, data: bytes) -> None:
    require(MEMBER.fullmatch(key) and (not key.endswith("/") or not data), "UNSAFE_MEMBER")
    require(len(data) <= MAX_FILE, "MEMBER_TOO_LARGE")
    if key.endswith((".json", ".jsonl", ".claim")):
        require(not SENSITIVE.search(data), "POSSIBLE_CREDENTIAL")
        if not key.endswith(".claim") and b"\\u" in data:
            rows = data.splitlines() if key.endswith(".jsonl") else [data]
            for row in rows:
                decoded = json.dumps(json.loads(row, object_pairs_hook=audit.unique), ensure_ascii=False)
                require(not SENSITIVE.search(decoded.encode()), "POSSIBLE_CREDENTIAL")


def collect(folder: Path, pin: str, role: str, files: Payload) -> Record:
    report, state = audit.verify(folder, pin)
    require(("pair" in state) == (role == "candidate"), "WRONG_ROLE")
    real = read(folder / "real.json")
    require(report["model"] == real["label"] == "MODEL_NOT_RUN" and not real["results"]
            and not real["unconfirmed_dispatches"], "REAL_EVIDENCE_FORBIDDEN")
    root = folder.parents[1]

    def copy(path: Path, *, empty: bool = False) -> None:
        name = role + "/" + path.relative_to(root).as_posix() + ("/" if empty else "")
        require(name not in files and MEMBER.fullmatch(name), "UNSAFE_MEMBER")
        require(len(files) < MAX_COUNT and safe(path).stat().st_size <= MAX_FILE, "MEMBER_TOO_LARGE")
        data = b"" if empty else content(path)
        accepted(name, data)
        files[name] = data

    for leaf in ("manifest.json", "manifest-receipt.json", "bank.json"):
        copy(root / leaf)
    for leaf in ("receipt.json", "offline.json", "real.json"):
        copy(folder / leaf)
    if role == "candidate":
        copy(folder / "paired.json")
    for channel in (read(folder / "offline.json"), real):
        for item in channel["attempts"]:
            require(re.fullmatch(ID, item["attempt"]) and re.fullmatch(ID, item["cell"]), "BAD_REFERENCE")
            attempt = safe(root / "attempts" / item["attempt"])
            require(not any(attempt.glob("turn-*.json")), "REAL_EVIDENCE_FORBIDDEN")
            for leaf in ("reserved.json", "receipt.json",
                         "trace.json" if item["status"] == "SCORED" else "failure.json"):
                copy(attempt / leaf)
            events = safe(root / "cells" / item["cell"] / "events")
            members = list(events.iterdir())
            if not members:
                copy(events, empty=True)
            for member in members:
                copy(member)
    return state


def select(initial: Path, initial_pin: str, candidate: Path | None = None,
           candidate_pin: str | None = None) -> tuple[Payload, Record]:
    require(bool(candidate) == bool(candidate_pin) and bool(initial_pin), "RECEIPT_PINS_REQUIRED")
    files: Payload = {}
    before = collect(initial, initial_pin, "initial", files)
    pins = {"initial": {"score": initial.name, "receipt_sha256": initial_pin}}
    counts = {"initial": len(before["channels"][audit.OFFLINE])}
    paired = None
    if candidate and candidate_pin:
        after = collect(candidate, candidate_pin, "candidate", files)
        paired = audit.pairs(before, after)
        pins["candidate"] = {"score": candidate.name, "receipt_sha256": candidate_pin}
        counts["candidate"] = len(after["channels"][audit.OFFLINE])
    index = {"schema": VERSION, "private": True, "model": "MODEL_NOT_RUN",
             "offline": "NOT A MODEL RESULT", "gate": "HOLD", "runs": pins,
             "counts": counts, "pairs": paired, "empty_events": sum(k.endswith("/") for k in files)}
    files["index.json"] = (json.dumps(index, indent=2, sort_keys=True) + "\n").encode()
    files["README.md"] = NOTICE
    files["check_codex_scores.py"] = content(Path(audit.__file__).resolve()).replace(b"\r\n", b"\n")
    require(len(files) <= MAX_COUNT and sum(map(len, files.values())) <= MAX_TOTAL, "BUNDLE_TOO_LARGE")
    return files, index


def encode(files: Payload) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "x") as archive:
        for key, data in sorted(files.items()):
            accepted(key, data)
            info = zipfile.ZipInfo(key)  # Fixed epoch, independent of the source timestamp.
            info.create_system = 3
            info.external_attr = ((stat.S_IFDIR | 0o700) << 16 | 0x10 if key.endswith("/")
                                  else (stat.S_IFREG | 0o600) << 16)
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return stream.getvalue()


def unpack(payload: bytes, dest: Path) -> None:
    # No extractall, commands, imports from the ZIP, links or user-selected member names.
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        entries = archive.infolist()
        names = [i.filename for i in entries]
        require(0 < len(names) <= MAX_COUNT and len(set(names)) == len(names), "DUPLICATE_OR_EMPTY")
        require(sum(i.file_size for i in entries) <= MAX_TOTAL, "BUNDLE_TOO_LARGE")
        for info in entries:
            mode = info.external_attr >> 16
            require(info.filename == info.orig_filename and MEMBER.fullmatch(info.filename)
                    and info.file_size <= MAX_FILE and not info.flag_bits & 1
                    and (stat.S_ISDIR(mode) if info.is_dir() else stat.S_ISREG(mode)),
                    "UNSAFE_MEMBER")
            target = dest / info.filename
            data = archive.read(info)  # checks CRC
            accepted(info.filename, data)
            if info.is_dir():
                target.mkdir(mode=0o700, parents=True)
            else:
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(data)


def verify(payload: bytes, pin: str) -> Record:
    checksum = digest(payload)
    require(checksum == pin and len(payload) <= MAX_TOTAL, "ARCHIVE_PIN_OR_SIZE")
    with tempfile.TemporaryDirectory(prefix="am-audit-") as folder:
        root = Path(folder).resolve(strict=True)
        unpack(payload, root)
        runs = read(root / "index.json")["runs"]
        require(set(runs) in ({"initial"}, {"initial", "candidate"}), "WRONG_ROLE")
        for entry in runs.values():
            require(re.fullmatch(ID, entry["score"]) and
                    re.fullmatch("[a-f0-9]{64}", entry["receipt_sha256"]), "INVALID_PIN_OR_SCORE")
        initial = runs["initial"]
        candidate = runs.get("candidate")
        files, index = select(
            root / "initial/scores" / initial["score"], initial["receipt_sha256"],
            root / "candidate/scores" / candidate["score"] if candidate else None,
            candidate["receipt_sha256"] if candidate else None,
        )
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            require(set(archive.namelist()) == set(files) and all(
                archive.read(key) == value for key, value in files.items()
            ), "NONCANONICAL_CONTENT")
    return {"status": "CONSISTENT", "archive_sha256": checksum, "bytes": len(payload),
            "members": len(files), **index}


def pack(output: Path, initial: Path, initial_pin: str, candidate: Path | None = None,
         candidate_pin: str | None = None) -> Record:
    require(output.is_absolute() and output.resolve() == output and not output.exists()
            and not output.is_symlink() and not output.is_junction()
            and ".git" not in (s.lower() for s in output.parts)
            and not any((p / "manifest.json").exists() for p in output.parents), "NEW_PRIVATE_DIRECTORY")
    repo = next((p for p in output.parents if (p / ".git").exists()), None)
    require(not repo or output.is_relative_to(repo / "runtime"), "PRIVATE_OUTPUT_REQUIRED")
    files, _ = select(initial, initial_pin, candidate, candidate_pin)
    payload = encode(files)
    report = verify(payload, digest(payload))
    output.mkdir(parents=True, mode=0o700)
    archive = output / "evidence.zip"
    with archive.open("xb") as stream:
        stream.write(payload)
    require(digest(content(archive)) == report["archive_sha256"], "PUBLICATION_DRIFT")
    with (output / "verification.json").open("xb") as stream:
        stream.write((json.dumps(report, sort_keys=True, indent=2) + "\n").encode())
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("pack", help="verify pinned score directories and write a new private bundle")
    create.add_argument("--initial", type=Path, required=True)
    create.add_argument("--initial-sha256", required=True)
    create.add_argument("--candidate", type=Path)
    create.add_argument("--candidate-sha256")
    create.add_argument("--out", type=Path, required=True)
    confirm = sub.add_parser("verify", help="verify a bundle with trusted local code and an independent pin")
    confirm.add_argument("--archive", type=Path, required=True)
    confirm.add_argument("--archive-sha256", required=True)
    args = parser.parse_args()
    try:
        if args.action == "pack":
            result = pack(args.out, args.initial, args.initial_sha256, args.candidate, args.candidate_sha256)
        else:
            require(safe(args.archive).stat().st_size <= MAX_TOTAL, "BUNDLE_TOO_LARGE")
            result = verify(content(args.archive), args.archive_sha256)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, LookupError, AttributeError, TypeError, OverflowError, RuntimeError,
            zipfile.BadZipFile, zlib.error, EOFError) as exc:
        reason = str(exc) if isinstance(exc, audit.Inconsistent) else "INVALID_EVIDENCE"
        print(json.dumps({"status": "REJECTED", "reason": reason}))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
