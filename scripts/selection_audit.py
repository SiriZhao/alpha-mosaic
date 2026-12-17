"""Check primary 10-K rankings and paths independently, using the same archived panel.

The reference ledger here expects no unpriced exits or locked holdings in this
specific primary rule. It intentionally rejects other execution assumptions.
"""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from scripts.selection_data import INPUTS, Panel, read_panel
from scripts.selection_sim import universe
from scripts.selection_study import PERIODS


def reference_rank(p: Panel, pool: str, active: np.ndarray, i: int) -> list[str]:
    day = p.date_at(i)
    ids = p.identities(i, pool)
    features = {}
    for j in np.flatnonzero((active[i - 125 : i + 1] & p.tradable[i - 125 : i + 1]).all(axis=0)):
        symbol = p.symbols[j]
        rows = [
            r
            for r in p.filings.get(ids.get(symbol, 0), [])
            if 0 < (day - r["filed"]).days <= 460 and (day - r["period"]).days <= 550
        ]
        if not rows:
            continue
        period = max(r["period"] for r in rows)
        same = [r for r in rows if r["period"] == period]
        if len(same) != 1:
            continue
        entry = same[0]
        features[symbol] = [
            p.prices[i - 21, j] / p.prices[i - 125, j] - 1,
            entry["income"] / entry["assets"],
            (entry["income"] - entry["prior_income"]) / entry["assets"],
        ]
    # The arithmetic sign and scaling of midranks do not affect an equal-weight order.
    points = pd.DataFrame.from_dict(features, orient="index").rank(method="average").sum(axis=1)
    ordered = sorted(features, key=lambda s: (-points.at[s], s))
    return ordered[: min(10, (len(ordered) + 1) // 2)]


def ledger(
    panel: Panel,
    members: np.ndarray,
    schedule: dict[int, list[int]],
    first: int,
    last: int,
    cost: float,
) -> np.ndarray:
    cash = 1.0
    units: dict[int, float] = {}
    nav = [1.0]
    for k in range(first - 1, last - 1):
        current = {j: q * float(panel.prices[k, j]) for j, q in units.items()}
        if any(not panel.tradable[k, j] for j in current if k in schedule or not members[k, j]):
            raise ValueError("reference needs a tradable exit")
        if k in schedule:
            before = cash + sum(current.values())
            wanted = schedule[k]
            weights = {j: 1 / len(wanted) for j in wanted if members[k, j] and panel.tradable[k, j]}
            low, high = 0.0, before
            for _ in range(56):
                post = (low + high) / 2
                turnover = sum(
                    abs(current.get(j, 0) - weights.get(j, 0) * post)
                    for j in current.keys() | weights.keys()
                )
                if post + cost * turnover > before:
                    high = post
                else:
                    low = post
            cash = low * (1 - sum(weights.values()))
            units = {j: low * w / float(panel.prices[k, j]) for j, w in weights.items()}
        else:
            for j in list(units):
                if not members[k, j]:
                    cash += units.pop(j) * float(panel.prices[k, j]) * (1 - cost)
        end = cash + sum(q * float(panel.prices[k + 1, j]) for j, q in units.items())
        if not math.isfinite(end) or end <= 0 or cash < -1e-10:
            raise ValueError("invalid or missing mark")
        nav.append(end)
    return np.asarray(nav)


def audit(panel: Panel, output: Path) -> None:
    content = json.loads((output / "details.json").read_text("utf8"))
    if content["input_digest"] != hashlib.sha256(INPUTS.read_bytes()).hexdigest():
        raise ValueError("different archive manifest")
    with (output / "summary.csv").open(encoding="utf8", newline="") as fh:
        records = list(csv.DictReader(fh))
    comparisons = 0
    decisions = 0
    for pool in ("dow", "sp500"):
        active = universe(panel, pool)
        for start, stop in PERIODS:
            group: dict[str, Any] = content["periods"][f"{pool}_{start}_{stop}"]
            first = int(panel.days.searchsorted(f"{start}-01-01"))
            last = int(panel.days.searchsorted(f"{stop + 1}-01-01"))
            schedule = {}
            for i, row in zip(range(first - 2, last - 2, 21), group["decisions"], strict=True):
                names = reference_rank(panel, pool, active, i)
                if (
                    row["day"] != str(panel.date_at(i))
                    or row["execution"] != str(panel.date_at(i + 1))
                    or row["selected"] != names
                    or not names
                ):
                    raise ValueError(f"ranking or execution date mismatch on {panel.date_at(i)}")
                schedule[i + 1] = [panel.symbols.index(s) for s in names]
                decisions += 1
            for bp in (15, 30):
                (record,) = [
                    r
                    for r in records
                    if r["pool"] == pool
                    and r["period"] == f"{start}-{stop}"
                    and r["strategy"] == "filing_strength"
                    and int(r["cost_bps"]) == bp
                ]
                path = ledger(panel, active, schedule, first, last, bp / 10000)
                annual = path[-1] ** (252 / (len(path) - 1)) - 1
                dd = np.min(path / np.maximum.accumulate(path) - 1)
                quarters = path[63::63] / path[:-63:63] - 1
                trial = group["paths"][f"filing_strength_{bp}"]
                np.testing.assert_allclose(
                    [annual, dd],
                    [float(record["cagr"]), float(record["max_drawdown"])],
                    rtol=0,
                    atol=1e-9,
                )
                np.testing.assert_allclose(quarters, trial["windows"], rtol=0, atol=1e-9)
                ref = panel.spy[first - 1 : last : 63]
                spy = ref[1:] / ref[:-1] - 1
                np.testing.assert_allclose(spy, group["benchmark"], rtol=0, atol=1e-9)
                if int((quarters > spy).sum()) != int(record["wins"]):
                    raise ValueError("win count mismatch")
                comparisons += 1
    print(f"Checked {decisions} decision rows and {comparisons} paths including SPY.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    audit(read_panel(args.source), args.output)
