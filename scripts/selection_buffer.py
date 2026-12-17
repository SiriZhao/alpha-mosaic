"""Post-hoc turnover experiment on the same frozen input panel and calendars."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from uuid import uuid4

import numpy as np

from alphamosaic.backtesting.selection import retained
from alphamosaic.evaluation.analytics import returns_metrics
from scripts.selection_data import Panel, read_panel
from scripts.selection_sim import Decision, decision, replay, universe
from scripts.selection_study import stats


def add_buffer(symbols: list[str], decisions: list[Decision], rule: str) -> str:
    prior: set[str] = set()
    label = f"{rule}_buffer"
    for d in decisions:
        count = int((d.weights[rule] > 0).sum())
        prior = set(retained(d.ranks[rule], prior, count))
        d.weights[label] = np.array([1 / count if s in prior else 0.0 for s in symbols])
    return label


def experiment(panel: Panel, pool: str, year: int, stop: int) -> list[dict]:
    active = universe(panel, pool)
    last = int(panel.days.searchsorted(f"{stop + 1}-01-01"))
    out = []
    for offset in (0, 7, 14):
        first = int(panel.days.searchsorted(f"{year}-01-01")) + offset
        market = panel.spy[first:last] / panel.spy[first - 1 : last - 1] - 1
        choices = [
            decision(panel, active, i, pool, explore=True) for i in range(first - 2, last - 2, 21)
        ]
        for rule in ("filing_strength", "earnings_core"):
            strategy = add_buffer(panel.symbols, choices, rule)
            for bps in (15, 30):
                daily, audit = replay(panel, active, choices, first, last, strategy, bps)
                base, before = replay(panel, active, choices, first, last, rule, bps)
                equal, eq = replay(panel, active, choices, first, last, "equal_pool", bps)
                stress = daily
                if audit["unpriced_exits"]:
                    stress, _ = replay(
                        panel, active, choices, first, last, strategy, bps, exit_loss=True
                    )
                metrics = stats(daily, market, equal, base)
                metrics["original_cagr"] = metrics.pop("covered_cagr")
                metrics["wins_original"] = metrics.pop("wins_covered")
                out.append(
                    {
                        "pool": pool,
                        "start": str(panel.date_at(first)),
                        "end": str(panel.date_at(last - 1)),
                        "offset": offset,
                        "strategy": strategy,
                        "cost_bps": bps,
                        **metrics,
                        "turnover": audit["turnover"],
                        "original_turnover": before["turnover"],
                        "unpriced_exits": len(audit["unpriced_exits"]),
                        "original_unpriced_exits": len(before["unpriced_exits"]),
                        "equal_unpriced_exits": len(eq["unpriced_exits"]),
                        "stress_cagr": returns_metrics(stress)["cagr"],
                        "evidence": "EXPLORATORY_ONLY",
                    }
                )
        print(pool, year, offset, "checked", flush=True)
    return out


def run(panel: Panel, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=False)
    rows = [
        row
        for pool in ("dow", "sp500")
        for year in (2015, 2020)
        for row in experiment(panel, pool, year, 2025)
    ]
    rows.extend(experiment(panel, "sp500", 2026, 2026))
    with (output / "buffer.csv").open("x", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: f"{v:.9f}" if isinstance(v, float) else v for k, v in row.items()})
    print("exploratory rows", len(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    destination = Path("runtime/selection-studies") / uuid4().hex
    print(destination, flush=True)
    run(read_panel(args.source, extension=True), destination)
