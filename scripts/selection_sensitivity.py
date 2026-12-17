"""Exploratory robustness checks. Do not pool shifted starts or treat them as independent."""

import argparse
import csv
from pathlib import Path
from uuid import uuid4

import numpy as np

from alphamosaic.evaluation.analytics import returns_metrics
from scripts.selection_data import Panel, read_panel
from scripts.selection_sim import Decision, decision, replay, universe
from scripts.selection_study import stats

CASES = ("filing_strength", "earnings_core", "floor_only", "equal_profitable")


def explore(panel: Panel, pool: str, year: int, stop: int) -> list[dict]:
    active = universe(panel, pool)
    last = int(panel.days.searchsorted(f"{stop + 1}-01-01"))
    out = []
    for offset in (0, 7, 14):
        first = int(panel.days.searchsorted(f"{year}-01-01")) + offset
        market = panel.spy[first:last] / panel.spy[first - 1 : last - 1] - 1
        choices = [
            decision(panel, active, i, pool, explore=True) for i in range(first - 2, last - 2, 21)
        ]
        rebuilds: dict[int, list[Decision]] = {}
        for bps in (15, 30):
            equal, eq_audit = replay(panel, active, choices, first, last, "equal_pool", bps)
            covered, co_audit = replay(panel, active, choices, first, last, "equal_profitable", bps)
            for strategy in CASES:
                daily, audit = replay(panel, active, choices, first, last, strategy, bps)
                stress = daily
                if audit["unpriced_exits"]:
                    stress, _ = replay(
                        panel, active, choices, first, last, strategy, bps, exit_loss=True
                    )
                row = {
                    "pool": pool,
                    "start": str(panel.date_at(first)),
                    "end": str(panel.date_at(last - 1)),
                    "offset": offset,
                    "strategy": strategy,
                    "cost_bps": bps,
                    **stats(daily, market, equal, covered),
                    "unpriced_exits": len(audit["unpriced_exits"]),
                    "equal_unpriced_exits": len(eq_audit["unpriced_exits"]),
                    "covered_unpriced_exits": len(co_audit["unpriced_exits"]),
                    "stress_cagr": returns_metrics(stress)["cagr"],
                    "turnover": audit["turnover"],
                    "evidence": "EXPLORATORY_ONLY",
                }
                for rank in (1, 2, 3):
                    k = f"without_top{rank}"
                    row[k] = row[k + "_unpriced"] = None
                if offset == 0 and bps == 15 and strategy in {"earnings_core", "filing_strength"}:
                    # Separately omit each leading contributor, rebuilding all ranks from scratch.
                    # These are after-the-fact diagnostics, never used for eligibility.
                    pnl = audit["contributions"]
                    for rank, j in enumerate(np.argsort(-pnl, kind="stable")[:3], 1):
                        if pnl[j] <= 0:
                            break
                        excluded = active.copy()
                        excluded[:, j] = False
                        if j not in rebuilds:
                            rebuilds[j] = [
                                decision(panel, excluded, d.day, pool, explore=True)
                                if d.weights["equal_pool"][j]
                                else d
                                for d in choices
                            ]
                        minus, check = replay(
                            panel, excluded, rebuilds[j], first, last, strategy, bps
                        )
                        row[f"without_top{rank}"] = returns_metrics(minus)["cagr"]
                        row[f"without_top{rank}_unpriced"] = len(check["unpriced_exits"])
                out.append(row)
        print(pool, year, offset, "checked", flush=True)
    return out


def run(panel: Panel, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for pool in ("dow", "sp500"):
        for year in (2015, 2020):
            rows.extend(explore(panel, pool, year, 2025))
    if panel.date_at(len(panel.days) - 1).year == 2026:
        rows.extend(explore(panel, "sp500", 2026, 2026))
    with (output / "sensitivity.csv").open("x", newline="", encoding="utf8") as stream:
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
