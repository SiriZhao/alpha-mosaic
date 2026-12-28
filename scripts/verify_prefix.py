"""Delete or disturb future observations in memory and replay the same real-data prefix.

This is a causal software test. Synthetic shocks never enter the archive,
research store, user ledger, or reported strategy returns.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import tempfile
from collections.abc import Callable
from dataclasses import fields, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import numpy as np
import pandas as pd
from pandas.util import hash_pandas_object

from alphamosaic.enhanced.allocation import Allocator
from alphamosaic.enhanced.archive import Panel, read_panel
from alphamosaic.enhanced.experiment import fingerprint
from alphamosaic.enhanced.ledger import Costs, Market
from alphamosaic.enhanced.reference import PROTOCOL_ID, total_return
from alphamosaic.enhanced.signals import feature_book, train

SEED = 20261227
DEFAULT_CUTOFFS = ("2020-03-23", "2022-10-14", "2025-04-08")
RULES = ("core_quality", "ridge", "three_sleeves", "industry_quality", "large_profit")
JOURNALS = (
    "daily.csv",
    "positions.csv.gz",
    "trades.csv.gz",
    "targets.csv.gz",
    "orders.csv.gz",
    "misses.csv.gz",
)


def intervention(panel: Panel, index: int, mode: str) -> Panel:
    """Copy only the requested prefix, or replace observations strictly after its cutoff."""
    if mode not in {"delete", "perturb"} or not 0 <= index < len(panel.days) - 1:
        raise ValueError("cutoff must precede the final archived session")
    cut = panel.date_at(index)
    first = index + 1
    rng = np.random.default_rng([SEED, index])
    # Copy every session array, including optional OHLC, actions and SPY data.
    arrays = {}
    for field in fields(panel):
        raw = getattr(panel, field.name)
        if isinstance(raw, np.ndarray) and len(raw):
            if len(raw) != len(panel.days):
                raise ValueError("misaligned input array")
            arrays[field.name] = raw[:first].copy() if mode == "delete" else raw.copy()
    filings = {}
    for cik, rows in panel.filings.items():
        kept = []
        for row in rows:
            if row["filed"] <= cut:
                kept.append(dict(row))
            elif mode == "perturb":
                kept.append(
                    {
                        **row,
                        "income": -row["income"],
                        "prior_income": -row["prior_income"],
                        "assets": row["assets"] * 1.15,
                    }
                )
        if kept:
            filings[cik] = kept
    links = {day: dict(m) for day, m in panel.links.items() if day <= cut}
    sectors = {day: dict(m) for day, m in panel.industry.items() if day <= cut}
    if mode == "perturb":
        after = slice(first, None)
        for name in (
            "prices",
            "close",
            "open",
            "volume",
            "dollar_volume",
            "spy",
            "spy_close",
            "spy_open",
            "spy_dollar_volume",
            "dividends",
            "spy_dividends",
        ):
            if name in arrays:
                rows = arrays[name][after]
                rows *= rng.uniform(0.7, 1.3, rows.shape)
        arrays["member"][after, ::35] = False
        arrays["tradable"][after, ::41] = False
        for day, mapping in panel.links.items():
            if day > cut:
                links[day] = {s: v for j, (s, v) in enumerate(sorted(mapping.items())) if j % 37}
        for day, mapping in panel.industry.items():
            if day > cut:
                sectors[day] = dict.fromkeys(mapping, "SHOCKED_GROUP")
    digest = hashlib.sha256(f"{panel.digest}/{mode}/{cut}".encode()).hexdigest()
    return replace(
        panel,
        days=panel.days[:first].copy() if mode == "delete" else panel.days.copy(),
        filings=filings,
        links=links,
        industry=sectors,
        digest=digest,
        metadata={"intervention": mode},
        **arrays,
    )


def journal_digest(folder: Path, until: str) -> dict[str, dict[str, Any]]:
    """Stable checksums of all exported rows including dates, names, quantities and prices."""
    out = {}
    for name in JOURNALS:
        path = folder / name
        if not path.is_file() or path.resolve().parent != folder.resolve():
            raise ValueError(f"missing journal {name}")
        opener = gzip.open if name.endswith(".gz") else open
        digest = hashlib.sha256()
        count = 0
        with opener(path, "rt", encoding="utf-8-sig", newline="") as source:
            rows = csv.reader(source)
            headers = next(rows)
            position = headers.index("date")
            digest.update(json.dumps(headers).encode())
            for row in rows:
                if row[position] <= until:
                    digest.update(json.dumps(row, separators=(",", ":")).encode())
                    count += 1
        out[name] = {"rows": count, "sha256": digest.hexdigest()}
    return out


def _features(panel: Panel, first: int) -> dict[int, pd.DataFrame]:
    # No disk feature cache, including on the reference run.
    return feature_book(panel, list(range(first - 2, len(panel.days) - 1, 7)), None, lambda _: None)


def _models(
    panel: Panel, book: dict[int, pd.DataFrame], first: int
) -> tuple[dict[int, np.ndarray | None], list[dict]]:
    return train(panel, book, list(range(first - 2, len(panel.days) - 1, 21)))


def _feature_digest(book: dict[int, pd.DataFrame], stop: int) -> str:
    digest = hashlib.sha256()
    # pandas.util exposes this helper through a dynamic module attribute.
    hash_rows = cast(Callable[[pd.DataFrame], pd.Series], hash_pandas_object)
    for i, rows in book.items():
        if i >= stop:
            continue
        digest.update(f"{i}/{tuple(rows.columns)}".encode())
        digest.update(hash_rows(rows).to_numpy().tobytes())
    return digest.hexdigest()


def _replay(
    panel: Panel,
    book: dict[int, pd.DataFrame],
    first: int,
    prices: np.ndarray,
    models: dict[int, np.ndarray | None],
    folder: Path,
    stop: int,
) -> None:
    engine = Market(panel, first, stop + 1, prices[: stop - first + 2], book, lambda _: None)
    for name in RULES:
        rule = Allocator(name, coefficients=models if name == "ridge" else {})
        engine.run(rule, Costs(), folder=folder / name)


def _audit(
    root: Path,
    workspace: Path,
    cutoffs: list[str],
    facts: Path | None,
    source_run: Path | None,
) -> dict[str, Any]:
    cache = None
    if facts is not None:
        if facts.is_symlink() or facts.stat().st_size > 32_000_000:
            raise ValueError("invalid normalized fact cache")
        content = facts.read_bytes()
        if (
            hashlib.sha256(content).hexdigest()
            != "66e8131560256b839c12425752cdfcb9bea1c129c8510e811db10168a0e275bb"
        ):
            raise ValueError("incorrect normalized fact digest")
        cache = workspace / "facts"
        cache.mkdir()
        (
            cache / "06a6072b38e2807a43431cbce293f4aa4f227add6fcafd7c856e30d8e66b941b.json"
        ).write_bytes(content)
    original = read_panel(root, cache=cache)
    first = int(original.days.searchsorted("2015-01-01"))
    benchmark = total_return(root / "supplement", pd.DatetimeIndex(original.days[first - 1 :]))
    baseline = _features(original, first)
    models, folds = _models(original, baseline, first)
    base = workspace / "base"
    _replay(original, baseline, first, benchmark, models, base, len(original.days) - 1)
    cases = []
    for through in cutoffs:
        end = int(original.days.searchsorted(through))
        if (
            end <= first
            or end >= len(original.days) - 1
            or original.date_at(end) != date.fromisoformat(through)
        ):
            raise ValueError("cutoff must be an observed development session before sample end")
        expected = {rule: journal_digest(base / rule, through) for rule in RULES}
        if source_run:
            for rule in RULES:
                if journal_digest(source_run / rule, through) != expected[rule]:
                    raise ValueError(
                        f"{rule}: reference prefix does not reproduce the supplied run"
                    )
        for mode in ("delete", "perturb"):
            print(f"Checking {through} {mode}", flush=True)
            altered = intervention(original, end, mode)
            variant = _features(altered, first)
            if sorted(i for i in variant if i < end) != sorted(i for i in baseline if i < end):
                raise ValueError("missing pre-cutoff features")
            for i, frame in variant.items():
                if i < end:
                    pd.testing.assert_frame_equal(frame, baseline[i], check_exact=True)
            pre = _feature_digest(variant, end)
            if pre != _feature_digest(baseline, end):
                raise ValueError("pre-cutoff feature checksum mismatch")
            if mode == "perturb" and _feature_digest(variant, len(altered.days)) == _feature_digest(
                baseline, len(original.days)
            ):
                raise ValueError("future shocks failed positive control")
            variant_models, variant_folds = _models(altered, variant, first)
            through_year = original.date_at(end).year
            past = [f for f in folds if f["test_year"] <= through_year]
            changed = [f for f in variant_folds if f["test_year"] <= through_year]
            for actual, prior in zip(changed, past, strict=True):
                for key, value in prior.items():
                    # A shortened outer year naturally has fewer remaining test dates.
                    if key != "test_dates" and actual[key] != value:
                        raise ValueError(f"changed {actual['test_year']} fold {key}")
                boundary = f"{actual['test_year']}-01-01"
                if actual["validation_last_label"] >= boundary:
                    raise ValueError("overlapping validation label")
            prices = benchmark[: end - first + 2].copy() if mode == "delete" else benchmark.copy()
            if mode == "perturb":
                prices[end - first + 2 :] *= 1.4
            folder = workspace / f"{through}-{mode}"
            # Replay through the common horizon with future rows still visible
            # to any buggy feature/decision code in the perturbed panel.
            _replay(altered, variant, first, prices, variant_models, folder, end)
            for name in RULES:
                current = journal_digest(folder / name, through)
                for file, expected_digest in expected[name].items():
                    if current[file] != expected_digest:
                        raise ValueError(f"{through} {mode} {name}: changed {file}")
            cases.append(
                {
                    "cutoff": through,
                    "intervention": mode,
                    "status": "PASS",
                    "future_sessions": len(original.days) - end - 1,
                    "features": pre,
                    "feature_dates": sum(i < end for i in variant),
                    "validated_years": [f["test_year"] for f in changed],
                    "updated_future_control": mode == "perturb",
                    "journals": expected,
                }
            )
            del altered, variant
    return {
        "status": "PASS",
        "scope": "HISTORICAL_PREFIX_SOFTWARE_TEST_ONLY",
        "seed": SEED,
        "engine": fingerprint(),
        "protocol": PROTOCOL_ID,
        "archive": original.digest,
        "reference_run": source_run.name if source_run is not None else None,
        "rules": RULES,
        "checks": cases,
        "completed_at": datetime.now(UTC).isoformat(),
        "limitations": [
            "The pre-cutoff vendor history is held fixed.",
            "No PIT certification or new performance sample.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--through", nargs="+", default=DEFAULT_CUTOFFS)
    parser.add_argument("--facts", type=Path)
    parser.add_argument(
        "--run", type=Path, help="Verify the matching base of an existing full study"
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or any(
        path is not None and output.is_relative_to(path.resolve())
        for path in (args.archive, args.run)
    ):
        raise ValueError("use a new output outside the archive and study")
    with tempfile.TemporaryDirectory(
        dir=output.parent, prefix=f"prefix-{uuid4().hex[:8]}-"
    ) as scratch:
        workspace = Path(scratch).resolve()
        if workspace.parent != output.parent:
            raise ValueError("untrusted scratch directory")
        report = _audit(args.archive, workspace, list(args.through), args.facts, args.run)
    with output.open("x", encoding="utf8") as fh:
        fh.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(f"PASS {len(report['checks'])} cutoffs/interventions across {len(RULES)} rules")


if __name__ == "__main__":
    main()
