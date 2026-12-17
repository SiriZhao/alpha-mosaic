"""Embed only aggregate research metrics in the single-file bilingual explorer."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site/index.html"
PREFIX = "const selectionData = "
KEYS = (
    "cagr",
    "market_cagr",
    "max_drawdown",
    "market_drawdown",
    "wins",
    "windows",
    "up_wins",
    "up_total",
    "other_wins",
    "other_total",
    "mean_excess",
    "ci_low",
    "ci_high",
    "turnover",
    "unpriced_exits",
    "stress_cagr",
    "sessions",
    "original_turnover",
    "original_cagr",
)
GROUPS = {
    "summary": (
        96,
        (
            "filing_strength",
            "price_strength",
            "diversified_tilt",
            "income_only",
            "price_covered",
            "filing_top50",
            "equal_pool",
            "equal_covered",
        ),
    ),
    "sensitivity": (120, ("earnings_core", "filing_strength", "floor_only", "equal_profitable")),
    "buffer": (60, ("filing_strength_buffer", "earnings_core_buffer")),
}


def snapshot_rows() -> dict[str, dict[str, float]]:
    with (ROOT / "docs/reference/selection-snapshot.csv").open(encoding="utf8", newline="") as fh:
        source = list(csv.DictReader(fh))
    fields = (
        "wins",
        "pooled_return",
        "pooled_spy",
        "omit_last_return",
        "omit_last_spy",
        "max_drawdown",
    )
    data = {}
    rules = {
        "multi_factor",
        "buy_and_hold",
        "price_strength",
        "filing_strength",
        "earnings_core",
        "diversified_tilt",
        "filing_strength_buffer",
        "earnings_core_buffer",
    }
    for row in source:
        rule, fee = row["strategy"], row["cost_bps"]
        key = f"{rule}|{fee}"
        if key in data or rule not in rules or fee not in {"15", "30"} or row["windows"] != "5":
            raise ValueError("unexpected snapshot comparison")
        data[key] = {name: float(row[name]) for name in fields}
    if len(data) != 16 or len({(r["pooled_spy"], r["omit_last_spy"]) for r in data.values()}) != 1:
        raise ValueError("missing scenario or benchmark mismatch")
    return data


def embedded() -> str:
    cases = {}
    comparison = {}
    for group, (size, rules) in GROUPS.items():
        with (ROOT / f"docs/reference/selection-{group}.csv").open(
            encoding="utf8", newline=""
        ) as fh:
            rows = list(csv.DictReader(fh))
        if len(rows) != size:
            raise ValueError(f"{group} must contain {size} rows")
        for row in rows:
            main = group == "summary"
            period = row["period"] if main else row["start"][:4] + "-" + row["end"][:4]
            offset = row.get("offset", "0")
            dimensions = [row["pool"], period, row["cost_bps"], offset]
            rule = row["strategy"]
            if (
                row["pool"] not in {"sp500", "dow"}
                or rule not in rules
                or row["cost_bps"] not in {"15", "30"}
            ):
                raise ValueError("unexpected study parameters")
            periods = ["2015-2025", "2020-2025"]
            if main:
                periods.append("2015-2019")
            elif row["pool"] == "sp500":
                periods.append("2026-2026")
            if period not in periods or offset not in ({"0"} if main else {"0", "7", "14"}):
                raise ValueError("invalid evaluation calendar")
            key = "|".join([group, rule, *dimensions])
            if key in cases or (main and row["screen"] != "NOT_QUALIFIED"):
                raise ValueError("inconsistent primary conclusion or duplicate selection row")
            sample = (rule.removesuffix("_buffer"), *dimensions)
            if group == "sensitivity":
                comparison[sample] = (row["turnover"], row["cagr"])
            if group == "buffer" and comparison[sample] != (
                row["original_turnover"],
                row["original_cagr"],
            ):
                raise ValueError("mismatched turnover pair")
            metrics = [float(row[k]) if row.get(k) else None for k in KEYS]
            if any(
                v is None and k not in {"ci_low", "ci_high", "original_turnover", "original_cagr"}
                for k, v in zip(KEYS, metrics, strict=True)
            ):
                raise ValueError(f"missing metric for {key}")
            if (
                int(row["up_total"]) + int(row["other_total"]) != int(row["windows"])
                or (int(row["up_wins"]) + int(row["other_wins"]) != int(row["wins"]))
                or int(row["windows"]) != int(row["sessions"]) // 63
            ):
                raise ValueError(f"inconsistent wins for {key}")
            if (int(row["windows"]) >= 20) != bool(row["ci_low"] and row["ci_high"]):
                raise ValueError(f"invalid interval for {key}")
            if not all(v is None or math.isfinite(v) for v in metrics):
                raise ValueError(f"invalid metric for {key}")
            cases[key] = metrics
    data = {
        "snapshot": snapshot_rows(),
        "fields": KEYS,
        "rules": {k: v[1] for k, v in GROUPS.items()},
        "cases": cases,
    }
    return PREFIX + json.dumps(data, separators=(",", ":"), allow_nan=False) + ";"


def main(write: bool) -> None:
    html = SITE.read_text(encoding="utf8")
    found = [line for line in html.splitlines() if line.startswith(PREFIX)]
    if len(found) != 1:
        raise ValueError("missing or duplicate selection data marker")
    expected = embedded()
    if write:
        SITE.write_text(html.replace(found[0], expected), encoding="utf8", newline="\n")
    elif found[0] != expected:
        raise ValueError("selection data drift. Run python scripts/selection_site.py --write")
    print(
        f"Verified {sum(n for n, _ in GROUPS.values())} aggregate selection cases and 16 snapshot comparisons."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    main(parser.parse_args().write)
