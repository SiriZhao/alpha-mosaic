"""Evaluate the same saved study under eight rules at two costs without fetching data."""

import argparse
import csv
import math
import re
from pathlib import Path
from uuid import uuid4

from alphamosaic.core.service import ApplicationService

RULES = (
    "multi_factor",
    "diversified_tilt",
    "buy_and_hold",
    "price_strength",
    "filing_strength",
    "earnings_core",
    "filing_strength_buffer",
    "earnings_core_buffer",
)


def compound(values: list[float]) -> float:
    return math.prod(1 + v for v in values) - 1


def compare(service: ApplicationService, run_id: str) -> list[dict]:
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("invalid saved study id")
    origin = service.study_report(run_id)
    if origin.get("acceptance") != "REAL_DATA" or origin.get("status") != "COMPLETED":
        raise ValueError("complete real filing study required")
    results = []
    common = None
    for rule in RULES:
        for cost in (15, 30):
            comparison = service.research_scenario(run_id, rule, cost * 2 / 3, cost / 3)
            if (
                comparison["status"] != "READY"
                or comparison["broker_enabled"]
                or comparison["paired_folds_truncated"]
            ):
                raise ValueError(f"unavailable scenario or incomplete window comparison for {rule}")
            case = comparison["scenario"]
            walk = case["walk_forward"]
            windows = comparison["paired_fold_returns"]
            if not walk or not windows or len(windows) < 2 or len(windows) != walk["fold_count"]:
                raise ValueError("at least two complete paired windows required")
            alignment = [(f["start"], f["end"], f["benchmarks"]["SPY"]) for f in windows]
            if common is not None and common != alignment:
                raise ValueError("benchmark or window alignment changed")
            common = alignment
            net = [f["scenario"] for f in windows]
            spy = [row[-1] for row in alignment]
            if not math.isclose(compound(net), walk["pooled_metrics"]["return"], abs_tol=1e-10):
                raise ValueError("pooled return mismatch")
            results.append(
                {
                    "strategy": rule,
                    "cost_bps": cost,
                    "windows": len(net),
                    "wins": sum(x > y for x, y in zip(net, spy, strict=True)),
                    "pooled_return": compound(net),
                    "pooled_spy": compound(spy),
                    "omit_last_return": compound(net[:-1]),
                    "omit_last_spy": compound(spy[:-1]),
                    "max_drawdown": walk["pooled_metrics"]["max_drawdown"],
                    "full_return": case["net_return_after_costs"],
                    "full_turnover": case["turnover"],
                    "fills": case["fill_count"],
                    "min_leave_one_out_excess": min(
                        compound(net[:i] + net[i + 1 :]) - compound(spy[:i] + spy[i + 1 :])
                        for i in range(len(net))
                    ),
                    "evidence": "HISTORICAL_RECONSTRUCTED",
                }
            )
    return results


def run(run_id: str) -> None:
    rows = compare(ApplicationService(), run_id)
    dest = Path("runtime/selection-studies") / uuid4().hex
    dest.mkdir(parents=True, exist_ok=False)
    with (dest / "snapshot.csv").open("x", newline="", encoding="utf8") as fh:
        writer = csv.DictWriter(fh, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: f"{v:.9f}" if isinstance(v, float) else v for k, v in row.items()})
    print(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", help="Verified local study with saved 10-Ks and SPY coverage")
    run(parser.parse_args().run_id)
