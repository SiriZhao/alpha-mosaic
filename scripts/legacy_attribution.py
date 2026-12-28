"""Explain the frozen SP500 result through a paired ladder and a separate dollar ledger.

All additional contrasts are post-hoc diagnostics. Never use them for promotion or
to infer causality, trade feasibility or strategy ranking in an unseen sample.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any
from uuid import uuid4

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.backtesting.selection import rank_units, select
from alphamosaic.enhanced.archive import Panel, read_panel
from scripts.legacy_events import RIGHTS, event_review
from scripts.legacy_ledger import linked_attribution
from scripts.selection_buffer import add_buffer
from scripts.selection_data import Panel as FrozenPanel
from scripts.selection_sim import Decision, decision, replay


def _cagr(daily: np.ndarray) -> float:
    if not len(daily) or not np.isfinite(daily).all() or min(daily) <= -1:
        raise ValueError("invalid historical returns")
    return float(np.prod(1 + daily) ** (252 / len(daily)) - 1)


def _equal(size: int, ids: np.ndarray) -> np.ndarray:
    output = np.zeros(size)
    if not len(ids):
        raise ValueError("empty comparison universe")
    output[ids] = 1 / len(ids)
    return output


def _quintiles(amounts: np.ndarray) -> list[str]:
    # Equal midranks avoid splitting ties across buckets.
    signed = rank_units(amounts.reshape(-1, 1))[:, 0] / len(amounts)
    return [f"Q{int(5 * (r + 1) / 2) + 1}" for r in signed]


def _decisions(panel: Panel, frozen: FrozenPanel, first: int, last: int) -> tuple:
    choices = []
    coverage = []
    identity = []
    distributions = []
    groups = {}
    reverse = []
    names = {s: j for j, s in enumerate(panel.symbols)}
    calendar = xcals.get_calendar("XNYS")
    for i in range(first - 2, last - 2, 21):
        old = decision(frozen, panel.member, i, "sp500", explore=True)
        choices.append(old)
        d = panel.date_at(i)
        filing = panel.eligible(i)
        mapping = panel.identities(i)
        conflicts = panel.identity_conflicts(i)
        sectors = panel.sectors(i)
        current = panel.member[i] & panel.tradable[i]
        prices = panel.member[i] & panel.tradable[i - 125 : i + 1].all(axis=0)
        strict = old.weights["equal_pool"] > 0
        ranked = old.ranks["filing_strength"]
        ids = [names[s] for s in ranked]
        assets = np.asarray([filing[s].assets for s in ranked])
        trends = panel.prices[i - 21, ids] / panel.prices[i - 125, ids] - 1
        fundamental = rank_units(
            np.asarray(
                [
                    [
                        filing[s].income / filing[s].assets,
                        (filing[s].income - filing[s].prior_income) / filing[s].assets,
                    ]
                    for s in ranked
                ]
            )
        ).sum(axis=1)
        order = np.lexsort((np.array(ranked), -fundamental))
        old.weights["income_top50"] = _equal(len(names), np.array(ids)[order[:50]])
        old.weights["equal_current"] = _equal(len(names), np.flatnonzero(current))
        old.weights["equal_history"] = _equal(len(names), np.flatnonzero(prices))
        old.weights["equal_identified"] = _equal(
            len(names), np.asarray([names[s] for s in mapping if strict[names[s]]])
        )
        history = {
            panel.symbols[j]: panel.prices[i - 125 : i + 1, j].tolist()
            for j in np.flatnonzero(prices)
        }
        report = frozen.reports(i, "sp500")
        for label, allowed in {
            "current_history": history,
            "same_cik_126": {
                s: v for s, v in history.items() if strict[names[s]] and s not in conflicts
            },
            "current_history_same_cik": {s: v for s, v in history.items() if s not in conflicts},
        }.items():
            chosen = select(
                allowed,
                report,
                calendar.session_close(d).to_pydatetime(),
                ReplayConfig(),
                "filing_strength",
            )
            old.weights[label] = np.array(
                [chosen.target.weights.get(s, 0.0) for s in panel.symbols]
            )
        coverage.append(
            {
                "signal": str(d),
                "map": str(panel.origin(i)),
                "members": int(panel.member[i].sum()),
                "current_tradable": int(current.sum()),
                "price_window": int(prices.sum()),
                "continuous_member": int(strict.sum()),
                "member_history_exclusions": int((prices & ~strict).sum()),
                "identified_with_history": int((old.weights["equal_identified"] > 0).sum()),
                "filings": len(ranked),
                "issuers": len({filing[s].cik for s in ranked}),
                "conflicting_lookback": len(conflicts),
                "conflicts_ranked": len(set(ranked) & conflicts),
                "conflicts_selected": len(set(old.selected) & conflicts),
                "modified_targets_no_membership": int(
                    np.sum(
                        np.abs(old.weights["current_history"] - old.weights["filing_strength"])
                        > 1e-10
                    )
                    // 2
                ),
                "modified_targets_identity_guard": int(
                    np.sum(
                        np.abs(old.weights["same_cik_126"] - old.weights["filing_strength"]) > 1e-10
                    )
                    // 2
                ),
            }
        )
        for j in np.flatnonzero(panel.member[i]):
            s = panel.symbols[j]
            identity.append(
                {
                    "signal": str(d),
                    "symbol": s,
                    "cik": str(mapping[s]) if s in mapping else None,
                    "map": str(panel.origin(i)),
                    "sector": sectors.get(s),
                    "conflict_126": s in conflicts,
                    "ranked": s in ranked,
                    "selected": s in old.selected,
                }
            )
        size_labels = _quintiles(assets)
        trend_labels = _quintiles(trends)
        groups[i] = {
            j: {
                "sector": sectors.get(panel.symbols[j], "MISSING"),
                "assets_bucket": size_labels[k],
                "momentum_bucket": trend_labels[k],
            }
            for k, j in enumerate(ids)
        }
        for group in ["sector", "assets_bucket", "momentum_bucket"]:
            values = defaultdict(lambda: np.zeros(2))
            for j, row in groups[i].items():
                values[row[group]] += np.array(
                    [old.weights["filing_strength"][j], old.weights["equal_covered"][j]]
                )
            for label, amount in values.items():
                distributions.append(
                    {
                        "signal": str(d),
                        "group": group,
                        "label": label,
                        "target": amount[0],
                        "same_coverage": amount[1],
                    }
                )
        # Subsequent returns below are diagnostics only. Drop no missing
        # observation silently. Record the failure and keep its value null.
        for k, j in enumerate(ids[:10]):
            end = i + 22
            eligible = end < last and bool(
                panel.tradable[i + 1 : end + 1, j].all() and panel.member[i + 1 : end + 1, j].all()
            )
            excess = None
            if eligible:
                excess = float(
                    panel.prices[end, j] / panel.prices[i + 1, j]
                    - panel.spy[end] / panel.spy[i + 1]
                )
            reverse.append(
                {
                    "signal": str(d),
                    "symbol": panel.symbols[j],
                    "lagged_trend": trends[k],
                    "momentum_bucket": trend_labels[k],
                    "next_21_excess": excess,
                    "status": "COVERED" if eligible else "INCOMPLETE_HORIZON_OR_GAP",
                }
            )
    for rule in ["filing_strength", "earnings_core"]:
        add_buffer(panel.symbols, choices, rule)
    return (
        choices,
        groups,
        {
            "coverage": pd.DataFrame(coverage),
            "identity": pd.DataFrame(identity),
            "distribution": pd.DataFrame(distributions),
            "momentum": pd.DataFrame(reverse),
        },
    )


def _missing(p: Panel, source: Path) -> pd.DataFrame:
    nt = pd.read_csv(source / "wide" / "no_trade_days.csv")
    flagged = {
        (s, d): kind
        for s, d, kind in nt[["ticker", "date", "kind"]].itertuples(index=False, name=None)
    }
    rows = []
    for i, j in zip(*np.where(p.member & ~np.isfinite(p.prices)), strict=True):
        s = p.symbols[j]
        d = str(p.date_at(i))
        prev = np.flatnonzero(p.tradable[:i, j])
        following = np.flatnonzero(p.tradable[i:, j])
        exits = np.flatnonzero(~p.member[i:, j])
        rows.append(
            {
                "date": d,
                "symbol": s,
                "previous_tradable": str(p.date_at(prev[-1])) if prev.size else None,
                "next_tradable_in_archive": str(p.date_at(i + following[0]))
                if following.size
                else None,
                "removed": str(p.date_at(i + exits[0])) if exits.size else None,
                "gap_note": flagged.get((s, d)),
                "terms_url": RIGHTS[s].source if s in RIGHTS else None,
            }
        )
    return pd.DataFrame(rows)


def _path(
    frozen: FrozenPanel, choices: list[Decision], first: int, last: int, name: str, bps: int
) -> tuple:
    daily, audit = replay(frozen, frozen.member, choices, first, last, name, bps)
    exits = audit["unpriced_exits"]
    stress = daily
    if exits:
        stress, _ = replay(frozen, frozen.member, choices, first, last, name, bps, exit_loss=True)
    wealth = np.r_[1.0, np.cumprod(1 + daily)]
    return (
        {
            "strategy": name,
            "bps": bps,
            "cagr": _cagr(daily),
            "loss_cagr": _cagr(stress),
            "drawdown": float(np.min(wealth / np.maximum.accumulate(wealth) - 1)),
            "turnover": audit["turnover"],
            "exits": int(audit["exit_count"]),
            "missed": int(audit["missed_entries"]),
            "locked": int(audit["locked_at_rebalance"]),
            "unpriced": len(exits),
            "status": "SCENARIO_ONLY" if exits else "HISTORICAL_RECONSTRUCTED",
        },
        daily,
        exits,
    )


def _waterfall(market: float, records: dict[tuple[str, int], dict]) -> pd.DataFrame:
    controls = [
        ("CURRENT_MEMBER_BASKET", "equal_current", 0),
        ("126_TRADABLE_PRICES", "equal_history", 0),
        ("126_MEMBER_DAYS", "equal_pool", 0),
        ("IDENTITY_COVERAGE", "equal_identified", 0),
        ("FILING_COVERAGE", "equal_covered", 0),
        ("FUNDAMENTAL_TOP_50", "income_top50", 0),
        ("ADD_TREND_TOP_50", "filing_top50", 0),
        ("CONCENTRATE_TOP_10", "filing_strength", 0),
        ("FEE", "filing_strength", 10),
        ("SLIPPAGE", "filing_strength", 15),
    ]
    before = stress_before = market
    rows = []
    for reason, case, bps in controls:
        record = records[(case, bps)]
        after, stress_after = record["cagr"], record["loss_cagr"]
        rows.append(
            {
                "step": reason,
                "case": case,
                "bps": bps,
                "cagr": after,
                "change": after - before,
                "loss_cagr": stress_after,
                "loss_change": stress_after - stress_before,
                "unpriced": record["unpriced"],
            }
        )
        before, stress_before = after, stress_after
    result = pd.DataFrame(rows)
    if abs(float(result.change.sum()) + market - before) > 1e-12:
        raise ValueError("attribution identity failed")
    return result


def run(source: Path, output: Path, cache: Path | None) -> None:
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError("write the analysis outside the read-only archive")
    output.mkdir(exist_ok=False, parents=True)
    p = read_panel(source, cache=cache)
    frozen = FrozenPanel(
        p.days, p.symbols, p.prices, p.tradable, p.member, p.filings, p.links, p.spy
    )
    first = int(p.days.searchsorted("2015-01-01"))
    last = int(p.days.searchsorted("2026-01-01"))
    spy = p.spy[first:last] / p.spy[first - 1 : last - 1] - 1
    meta: dict[str, Any] = {
        "status": "POST_HOC_ATTRIBUTION_ONLY",
        "alpha_status": "NO_DEMONSTRATED_ALPHA",
        "archive": p.metadata,
        "start": str(p.date_at(first)),
        "end": str(p.date_at(last - 1)),
        "spy_cagr": _cagr(spy),
        "ledgers": {},
        "assumptions": {
            "simulation": "FRACTIONAL_ADJUSTED_UNITS_NEXT_CLOSE",
            "unpriced": "RECOVER_LAST_MARK_LESS_COST_OR_TOTAL_LOSS",
            "cash": "ZERO_INTEREST",
            "tax": "PRE_PERSONAL_TAX",
            "groups": "DATED_GICS_AND_RELATIVE_QUINTILES_OF_10K_ASSETS_AND_SKIP_MOMENTUM",
            "claims": "AFTER_THE_FACT_RIGHTS_ONLY",
            "benchmark": "SPY_ADJUSTED_CLOSE_PROXY",
        },
    }
    choices, groups, tables = _decisions(p, frozen, first, last)
    print("decision rows", len(choices), flush=True)
    tables["missing"] = _missing(p, source)
    tables["events"] = pd.DataFrame(event_review(p))
    paths = {}
    events = []
    ledgers = {}
    for name in sorted(choices[0].weights):
        for cost in [0, 10, 15, 30] if name == "filing_strength" else [0, 15, 30]:
            row, daily, assumptions = _path(frozen, choices, first, last, name, cost)
            paths[name, cost] = row
            for event in assumptions:
                events.append(
                    {
                        "strategy": name,
                        "bps": cost,
                        **event,
                        "terms_url": RIGHTS[event["symbol"]].source
                        if event["symbol"] in RIGHTS
                        else None,
                    }
                )
            if name in ("filing_strength", "filing_strength_buffer") and cost == 15:
                summary, frames = linked_attribution(p, choices, first, last, name, daily, groups)
                meta["ledgers"][name] = summary
                for key, df in frames.items():
                    ledgers[name + "_" + key] = df
        print(name, "checked", flush=True)
    tables["paths"] = pd.DataFrame(list(paths.values()))
    tables["waterfall"] = _waterfall(meta["spy_cagr"], paths)
    tables["exits"] = pd.DataFrame(events)
    phases = []
    for offset in (0, 7, 14):
        start = first + offset
        if offset:
            grid = [
                decision(frozen, p.member, i, "sp500", explore=True)
                for i in range(start - 2, last - 2, 21)
            ]
            add_buffer(p.symbols, grid, "filing_strength")
        else:
            grid = choices
        for name in ["filing_strength", "filing_strength_buffer"]:
            detail, _, _ = _path(frozen, grid, start, last, name, 15)
            phases.append(
                {
                    **detail,
                    "offset": offset,
                    "start": str(p.date_at(start)),
                    "spy_cagr": _cagr(spy[offset:]),
                }
            )
    tables["phases"] = pd.DataFrame(phases)
    for key, table in {**tables, **ledgers}.items():
        path = output / f"{key}.csv"
        table.to_csv(path, index=False, encoding="utf8", lineterminator="\n", mode="x")
    meta["files"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(output.glob("*.csv"))
    }
    (output / "attribution.json").write_text(
        json.dumps(meta, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    print(output)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("source", type=Path)
    args.add_argument("--cache", type=Path)
    args.add_argument("--output", type=Path)
    parsed = args.parse_args()
    destination = parsed.output or Path("runtime/legacy-attribution") / uuid4().hex
    print(destination, flush=True)
    run(parsed.source, destination, parsed.cache)
