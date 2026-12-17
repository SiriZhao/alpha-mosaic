"""Reproduce the predeclared selection comparison. No network, brokerage or database writes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np

from alphamosaic.evaluation.analytics import returns_metrics
from alphamosaic.evaluation.consistency import paired_consistency
from scripts.quant_study import windows
from scripts.selection_data import INPUTS, Panel, read_panel
from scripts.selection_sim import Decision, decision, replay, universe

PERIODS = ((2015, 2019), (2020, 2025), (2015, 2025))


def family_pvalues(series: np.ndarray) -> list[float]:
    """Centered four-window block bootstrap, max mean over the paired hypothesis family."""
    if series.ndim != 2 or not np.isfinite(series).all() or series.shape[1] < 4:
        raise ValueError("finite paired windows required")
    n = series.shape[1]
    observed = series.mean(axis=1)
    centered = series - observed[:, None]
    starts = np.random.default_rng(42).integers(0, n, size=(5000, (n + 3) // 4))
    indices = ((starts[..., None] + np.arange(4)) % n).reshape(5000, -1)[:, :n]
    maxima = np.max(centered[:, indices].mean(axis=2), axis=0)
    # Additional Bonferroni factor across the two pools and three periods.
    return [min(1.0, 6 * (1 + int((maxima >= x).sum())) / 5001) for x in observed]


def stats(
    daily: np.ndarray,
    market: np.ndarray,
    equal: np.ndarray,
    covered: np.ndarray,
) -> dict[str, Any]:
    if not (len(daily) == len(market) == len(equal) == len(covered)):
        raise ValueError("different benchmark dates")
    net = np.asarray(windows(daily))
    spy = np.asarray(windows(market))
    gap = net - spy
    up = spy > 0
    total = returns_metrics(daily)
    compare = paired_consistency(net.tolist(), spy.tolist(), 63)
    ci = compare["mean_excess_block_ci95"] or [None, None]
    return {
        "sessions": len(daily),
        "cagr": total["cagr"],
        "market_cagr": returns_metrics(market)["cagr"],
        "equal_cagr": returns_metrics(equal)["cagr"],
        "covered_cagr": returns_metrics(covered)["cagr"],
        "max_drawdown": total["max_drawdown"],
        "market_drawdown": returns_metrics(market)["max_drawdown"],
        "windows": len(net),
        "wins": compare["wins"],
        "mean_excess": compare["mean_excess"],
        "ci_low": ci[0],
        "ci_high": ci[1],
        "worst_excess": compare["worst_excess"],
        "wins_equal": int((net > windows(equal)).sum()),
        "wins_covered": int((net > windows(covered)).sum()),
        "up_wins": int(((gap > 0) & up).sum()),
        "up_total": int(up.sum()),
        "other_wins": int(((gap > 0) & ~up).sum()),
        "other_total": int((~up).sum()),
        "raw_screen": compare["status"],
    }


def evaluate(
    panel: Panel, pool: str, start: int, end: int, active: np.ndarray, cache: dict[int, Decision]
) -> tuple[list[dict], dict]:
    first = int(panel.days.searchsorted(f"{start}-01-01"))
    last = int(panel.days.searchsorted(f"{end + 1}-01-01"))
    market = panel.spy[first:last] / panel.spy[first - 1 : last - 1] - 1
    choices = []
    for i in range(first - 2, last - 2, 21):
        if i not in cache:
            cache[i] = decision(panel, active, i, pool)
        choices.append(cache[i])
    rows = []
    details: dict[str, Any] = {
        "start": str(panel.date_at(first)),
        "end": str(panel.date_at(last - 1)),
        "scored_through": str(panel.date_at(first + len(market) // 63 * 63 - 1)),
        "decisions": [
            {
                "day": str(panel.date_at(d.day)),
                "execution": str(panel.date_at(d.day + 1)),
                **d.counts,
                "selected": d.selected,
            }
            for d in choices
        ],
        "benchmark": windows(market),
        "paths": {},
    }
    gaps = []
    for cost in (15, 30):
        paths = {
            name: replay(panel, active, choices, first, last, name, cost)
            for name in choices[0].weights
        }
        for name, (daily, audit) in paths.items():
            audit.pop("contributions")
            n = len(audit["unpriced_exits"])
            stress = daily
            if n:
                stress, _ = replay(panel, active, choices, first, last, name, cost, exit_loss=True)
            fields = stats(daily, market, paths["equal_pool"][0], paths["equal_covered"][0])
            row = {
                "pool": pool,
                "period": f"{start}-{end}",
                "strategy": name,
                "cost_bps": cost,
                **fields,
                "turnover": audit["turnover"],
                "unpriced_exits": n,
                "stress_cagr": returns_metrics(stress)["cagr"],
                "coverage": sum(d.counts["filings"] for d in choices)
                / sum(d.counts["members"] for d in choices),
                "evidence": "EXIT_SCENARIOS_ONLY" if n else "HISTORICAL_RECONSTRUCTED",
            }
            rows.append(row)
            gaps.append(np.array(windows(daily)) - np.array(details["benchmark"]))
            details["paths"][f"{name}_{cost}"] = {
                "windows": windows(daily),
                "stress_windows": windows(stress),
                **audit,
            }
    for row, p in zip(rows, family_pvalues(np.array(gaps)), strict=True):
        row["adjusted_p"] = p
        row["screen"] = (
            "HISTORICAL_SCREEN_ONLY"
            if row["raw_screen"] == "HISTORICAL_SCREEN_ONLY"
            and row["unpriced_exits"] == 0
            and p < 0.05
            else "NOT_QUALIFIED"
        )
    return rows, details


def run(panel: Panel, output: Path) -> None:
    output.mkdir(exist_ok=False, parents=True)
    rows = []
    details = {
        "input_digest": hashlib.sha256(INPUTS.read_bytes()).hexdigest(),
        "alpha_status": "NO_DEMONSTRATED_ALPHA",
        "evidence": "HISTORICAL_RECONSTRUCTED",
        "missing_member_prices": int((panel.member & ~np.isfinite(panel.prices)).sum()),
        "member_days": int(panel.member.sum()),
        "periods": {},
    }
    for pool in ("dow", "sp500"):
        active = universe(panel, pool)
        cache: dict[int, Decision] = {}
        for start, end in PERIODS:
            section, data = evaluate(panel, pool, start, end, active, cache)
            rows.extend(section)
            details["periods"][f"{pool}_{start}_{end}"] = data
            print(pool, start, end, len(data["decisions"]), "decisions", flush=True)
    (output / "details.json").write_text(
        json.dumps(details, indent=2, allow_nan=False) + "\n", encoding="utf8", newline="\n"
    )
    with (output / "summary.csv").open("x", newline="", encoding="utf8") as fh:
        writer = csv.DictWriter(fh, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: f"{v:.9f}" if isinstance(v, float) else v for k, v in row.items()})
    print("rows", len(rows), "screened", sum(r["screen"] != "NOT_QUALIFIED" for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    destination = Path("runtime/selection-studies") / uuid4().hex
    print(destination, flush=True)
    run(read_panel(args.source), destination)
