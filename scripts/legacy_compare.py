"""Compare all four frozen studies with the shipped CSV archive, preserving discrepancies."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from uuid import uuid4

TOLERANCE = 1e-9
NAMES = {"summary": 96, "sensitivity": 120, "buffer": 60, "snapshot": 16}


def _read(path: Path) -> tuple[bytes, list[list[str]]]:
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return raw, list(csv.reader(raw.decode("utf8").splitlines()))


def compare(reference: Path, reproduced: Path, expected: int) -> dict:
    truth, rows = _read(reference)
    actual, data = _read(reproduced)
    if (
        not rows
        or not data
        or data[0] != rows[0]
        or len(rows) != expected + 1
        or len(data) != len(rows)
    ):
        raise ValueError(f"schema or row count mismatch for {reference.name}")
    worst = 0.0
    differences = []
    for i, (a, b) in enumerate(zip(rows[1:], data[1:], strict=True), 1):
        for field, x, y in zip(rows[0], a, b, strict=True):
            if x == y:
                continue
            try:
                distance = abs(float(x) - float(y))
            except ValueError:
                distance = None
            if distance is not None and distance <= TOLERANCE:
                worst = max(worst, distance)
            else:
                differences.append({"row": i, "field": field, "reference": x, "actual": y})
    return {
        "id": reproduced.parent.name,
        "rows": len(data) - 1,
        "within_tolerance": not differences,
        "normalized_identical": truth == actual,
        "max_tolerated_difference": worst,
        "reference_sha256_lf": hashlib.sha256(truth).hexdigest(),
        "actual_sha256_lf": hashlib.sha256(actual).hexdigest(),
        "differences": differences,
    }


def run(reproductions: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=False)
    reference = Path(__file__).resolve().parents[1] / "docs" / "reference"
    files = {}
    for case, count in NAMES.items():
        paths = list(reproductions.glob(f"*/{case}.csv"))
        if len(paths) != 1:
            raise ValueError(f"expected a single frozen {case} run, found {len(paths)}")
        files[case] = compare(reference / f"selection-{case}.csv", paths[0], count)
    result = {
        "frozen_sha": "6f5d56ea127ee1ceefda4c6adc1be74c693d6b40",
        "tolerance": TOLERANCE,
        "checks": files,
        "rows": sum(NAMES.values()),
        "matched": all(row["within_tolerance"] for row in files.values()),
        "all_lf_identical": all(row["normalized_identical"] for row in files.values()),
        "scope": "ARCHIVE_REPRODUCTION_ONLY",
    }
    (output / "comparison.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reproductions", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    destination = args.output or Path("runtime/legacy-comparison") / uuid4().hex
    comparison = run(args.reproductions, destination)
    print(destination)
    print(json.dumps(comparison, indent=2))
    if not comparison["matched"]:
        raise SystemExit(1)
