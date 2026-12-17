"""Dynamic-universe research on reconstructed close-to-close total return proxies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import exchange_calendars as xcals
import numpy as np

from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.backtesting.selection import rank_units, select
from alphamosaic.backtesting.tilts import diversified_weights
from scripts.selection_data import Panel, dow_members


@dataclass
class Decision:
    day: int
    weights: dict[str, np.ndarray]
    counts: dict[str, int]
    selected: list[str]
    ranks: dict[str, list[str]] = field(default_factory=dict)


def universe(panel: Panel, pool: str) -> np.ndarray:
    if pool == "sp500":
        return panel.member
    if pool != "dow":
        raise ValueError("invalid selection study pool")
    lookup = {s: i for i, s in enumerate(panel.symbols)}
    active = np.zeros_like(panel.member)
    for i, day in enumerate(panel.days):
        active[i, [lookup[s] for s in dow_members(day.date().isoformat())]] = True
    if not np.isfinite(panel.prices[active]).all():
        raise ValueError("missing Dow prices")
    return active


def decision(
    panel: Panel, active: np.ndarray, i: int, pool: str, *, explore: bool = False
) -> Decision:
    if i < 125 or i >= len(panel.days):
        raise ValueError("insufficient warmup")
    # Restrict the trailing window to confirmed membership. A reused or
    # newly admitted price label cannot contribute an earlier listing history.
    start = i - 125
    mask = (active[start : i + 1] & panel.tradable[start : i + 1]).all(axis=0)
    symbols = panel.symbols
    history = {symbols[j]: panel.prices[start : i + 1, j].tolist() for j in np.flatnonzero(mask)}
    when = xcals.get_calendar("XNYS").session_close(panel.date_at(i)).to_pydatetime()
    filings = panel.reports(i, pool)
    full = select(history, filings, when, ReplayConfig(), "filing_strength")
    price = select(history, [], when, ReplayConfig(), "price_strength")
    eligible = [row["symbol"] for row in full.ranked]
    if len(eligible) < 2:
        raise ValueError(f"{pool} {panel.date_at(i)}: insufficient filings for comparison")
    scores = rank_units(
        np.array([[row["income_to_assets"], row["income_change_to_assets"]] for row in full.ranked])
    ).sum(axis=1)
    fundamental = [s for _, s in sorted(zip(-scores, eligible, strict=True))]
    ranked = sorted(full.ranked, key=lambda r: (-r["momentum_125_skip_21"], r["symbol"]))

    def equal(names: list[str], cap: int | None = None) -> dict[str, float]:
        if cap:
            names = names[: min(cap, (len(names) + 1) // 2)]
        return {s: 1 / len(names) for s in names}

    weights = {
        "filing_strength": full.target.weights,
        "price_strength": price.target.weights,
        "equal_pool": equal(list(history)),
        "equal_covered": equal(eligible),
        "income_only": equal(fundamental, 10),
        "price_covered": equal([r["symbol"] for r in ranked], 10),
        "filing_top50": equal(eligible, 50),
    }
    ranks = {"filing_strength": eligible}
    if explore:
        core = select(history, filings, when, ReplayConfig(), "earnings_core")
        ranks["earnings_core"] = [row["symbol"] for row in core.ranked]
        survivors = sorted(core.ranked, key=lambda r: (-r["lower_annual_income_usd"], r["symbol"]))
        if len(survivors) < 2:
            raise ValueError("insufficient profitable firms")
        names = [r["symbol"] for r in survivors]
        weights.update(
            earnings_core=core.target.weights,
            equal_profitable=equal(names),
            floor_only=equal(names, 10),
        )
    else:
        weights["diversified_tilt"] = diversified_weights(history, ReplayConfig())
    return Decision(
        i,
        {case: np.array([w.get(s, 0.0) for s in symbols]) for case, w in weights.items()},
        {
            "members": int(active[i].sum()),
            "prices": len(history),
            "filings": len(eligible),
            "issuers": len({r["cik"] for r in full.ranked}),
        },
        list(full.target.weights),
        ranks,
    )


def trade(
    current: np.ndarray,
    target: np.ndarray,
    locked: np.ndarray,
    cost: float,
) -> tuple[np.ndarray, float, float]:
    """Post-cost target weights. Unsaleable positions retain their exact dollar value."""
    if (target < 0).any() or target.sum() > 1 + 1e-10 or not np.isfinite(target).all():
        raise ValueError("invalid weights")
    if not 0 <= cost <= 0.1:
        raise ValueError("invalid cost")
    value = 1.0
    fixed = np.where(locked, current, 0.0)
    fixed_value = float(fixed.sum())
    desired = np.where(locked, 0, target)
    budget = float(desired.sum())
    for _ in range(25):
        scale = min(value, max(value - fixed_value, 0) / budget) if budget else 0
        dollars = fixed + desired * scale
        turnover = float(np.abs(dollars - current).sum())
        next_value = 1.0 - cost * turnover
        if abs(value - next_value) < 1e-13:
            if dollars.sum() > next_value + 1e-10:
                raise ValueError("negative cash")
            return dollars / next_value, next_value, turnover
        value = next_value
    raise ValueError("failed to reconcile post-cost holdings")


def replay(
    panel: Panel,
    active: np.ndarray,
    choices: list[Decision],
    first: int,
    last: int,
    name: str,
    cost_bps: int,
    *,
    exit_loss: bool = False,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Sell on the effective removal close. Unpriced exits are explicit scenario assumptions."""
    schedule = {d.day + 1: d.weights[name] for d in choices}
    if sorted(schedule) != list(range(first - 1, last - 1, 21)):
        raise ValueError("incomplete or overlapping decision schedule")
    weights = np.zeros(len(panel.symbols))
    nav = 1.0
    contributions = np.zeros(len(panel.symbols))
    returns = []
    turnover = 0.0
    assumptions: list[dict[str, Any]] = []
    exits = locks = missed = 0
    for i in range(first - 1, last - 1):
        held = weights > 0
        removed = held & ~active[i]
        tradable = panel.tradable[i]
        # An index exit with no tradable quote cannot be presented as a fill.
        # Compare last-mark cash conversion with complete loss; disclose both.
        unpriced = removed & ~tradable
        penalty = 1.0
        if unpriced.any():
            for j in np.flatnonzero(unpriced):
                assumptions.append(
                    {
                        "date": str(panel.date_at(i)),
                        "symbol": panel.symbols[j],
                        "exposure": float(weights[j]),
                    }
                )
            if exit_loss:
                penalty -= float(weights[unpriced].sum())
                if penalty <= 0:
                    raise ValueError("all capital lost on unpriced exits")
                weights[unpriced] = 0.0
                weights /= penalty
        exits += int(removed.sum())
        factor = 1.0
        if i in schedule or removed.any():
            locked = (~tradable & active[i]) & (weights > 0)
            locks += int(locked.sum())
            if i in schedule:
                wanted = schedule[i]
                missed += int(((wanted > 0) & ~(active[i] & tradable)).sum())
                new = np.where(tradable & active[i], wanted, 0.0)
            else:
                # Keep the non-exiting positions fixed, with proceeds left in cash.
                locked = active[i] & (weights > 0)
                new = np.zeros_like(weights)
            weights, factor, amount = trade(weights, new, locked, cost_bps / 10000)
            turnover += amount
        ids = np.flatnonzero(weights > 0)
        before, after = panel.prices[i, ids], panel.prices[i + 1, ids]
        if not np.isfinite(before).all() or (before <= 0).any():
            raise ValueError("unpriced live position")
        no_mark = ~np.isfinite(after)
        if (after <= 0).any():
            raise ValueError("invalid member mark")
        # No unobserved price is filled. An unresolved claim leaves the portfolio
        # under one of two explicitly modelled cash recovery scenarios only.
        quoted = ids[~no_mark]
        relative = after[~no_mark] / before[~no_mark]
        gain = 1 + float(weights[quoted] @ (relative - 1))
        for j in ids[no_mark]:
            assumptions.append(
                {
                    "date": str(panel.date_at(i + 1)),
                    "symbol": panel.symbols[j],
                    "exposure": float(weights[j]),
                }
            )
            gain -= float(weights[j]) * (1.0 if exit_loss else cost_bps / 10000)
            if not exit_loss:
                turnover += float(weights[j])
            weights[j] = 0.0
            exits += 1
        if gain <= 0 or not np.isfinite(gain):
            raise ValueError("nonpositive or invalid net wealth")
        contributions[quoted] += nav * penalty * factor * weights[quoted] * (relative - 1)
        nav *= penalty * factor * gain
        weights[quoted] *= relative / gain
        returns.append(penalty * factor * gain - 1)
    end_missing = (~np.isfinite(panel.prices[last - 1])) & (weights > 0)
    if end_missing.any():
        raise ValueError("unresolved terminal mark")
    return np.asarray(returns), {
        "turnover": turnover,
        "contributions": contributions,
        "exit_count": exits,
        "unpriced_exits": assumptions,
        "locked_at_rebalance": locks,
        "missed_entries": missed,
    }
