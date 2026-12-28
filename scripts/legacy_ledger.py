"""Independent daily share ledger and linked active P&L of fully marked old paths.

No performance functions are imported. Forensic controls with incomplete exits
remain separate. Amounts start at USD 100,000 in a fractional adjusted-unit model.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd

from alphamosaic.enhanced.archive import Panel
from scripts.selection_sim import Decision

INITIAL = 100_000.0
COMMISSION = 0.001
SLIPPAGE = 0.0005
COST = COMMISSION + SLIPPAGE


def _post_cost(
    before: float, current: dict[int, float], desired: list[int]
) -> tuple[float, dict[int, float]]:
    """Solve in currency units with bisection, independently of the vector replay."""
    if before <= 0 or len(set(desired)) != len(desired):
        raise ValueError("invalid capital or duplicate targets")
    low, high = 0.0, before
    for _ in range(60):
        candidate = (low + high) / 2
        each = candidate / len(desired) if desired else 0.0
        turnover = math.fsum(
            abs(current.get(j, 0) - (each if j in desired else 0.0))
            for j in current.keys() | set(desired)
        )
        if candidate + turnover * COST > before:
            high = candidate
        else:
            low = candidate
    return low, {j: low / len(desired) for j in desired}


def linked_attribution(
    panel: Panel,
    choices: list[Decision],
    first: int,
    last: int,
    name: str,
    vector: np.ndarray,
    groups: dict[int, dict[int, dict[str, str]]],
) -> tuple[dict[str, Any], dict[str, pd.DataFrame]]:
    """Per position, compare the same beginning dollars with SPY, including idle cash.

    Link today's active dollar P&L to the final day by compounding subsequent
    SPY returns. Cost is paid at the start, including foregone SPY on that cost.
    The linked total must equal the exact gap between both terminal balances.
    """
    schedule = {d.day + 1: d for d in choices}
    balance = INITIAL
    values: dict[int, float] = {}
    book: dict[int, float] = {}
    uninvested = INITIAL
    dollars: list[float] = []
    ledgers: list[dict] = []
    holdings: list[dict] = []
    fills: list[dict] = []
    total = defaultdict(float)
    latest: dict[int, dict[str, str]] = {}
    for i in range(first - 1, last - 1):
        before = balance
        removed = [j for j in book if not panel.member[i, j]]
        if any(not panel.tradable[i, j] for j in removed):
            raise ValueError("reference ledger needs priced exits")
        if i in schedule:
            signal = schedule[i]
            latest = groups[i - 1]
            wanted = [int(j) for j in np.flatnonzero(signal.weights[name] > 0)]
            if not all(
                math.isclose(float(signal.weights[name][j]), 1 / len(wanted), abs_tol=1e-12)
                for j in wanted
            ):
                raise ValueError("independent ledger only handles equal-weight rules")
            if any(not panel.member[i, j] or not panel.tradable[i, j] for j in wanted) or any(
                not panel.tradable[i, j] for j in book
            ):
                raise ValueError("unfilled or locked positions require another ledger")
            _, targets = _post_cost(before, values, wanted)
        else:
            targets = {j: v for j, v in values.items() if j not in removed}
        daily_turnover = 0.0
        if i in schedule or removed:
            for j in sorted(values.keys() | targets.keys()):
                amount = targets.get(j, 0.0) - values.get(j, 0.0)
                if abs(amount) < 1e-9:
                    continue
                daily_turnover += abs(amount)
                fills.append(
                    {
                        "trade_date": str(panel.date_at(i)),
                        "symbol": panel.symbols[j],
                        "adjusted_units_delta": amount / panel.prices[i, j],
                        "notional": amount,
                        "commission": abs(amount) * COMMISSION,
                        "slippage": abs(amount) * SLIPPAGE,
                        "forced_exit": j in removed,
                    }
                )
            book = {j: v / panel.prices[i, j] for j, v in targets.items()}
            uninvested = before - math.fsum(targets.values()) - COST * daily_turnover
        if uninvested < -1e-7:
            raise ValueError("negative cash")
        uninvested = max(0.0, uninvested)
        end = str(panel.date_at(i + 1))
        spy_ret = panel.spy[i + 1] / panel.spy[i] - 1
        link = panel.spy[last - 1] / panel.spy[i + 1]
        values = {j: q * panel.prices[i + 1, j] for j, q in book.items()}
        balance = uninvested + math.fsum(values.values())
        if not math.isfinite(balance) or balance <= 0:
            raise ValueError("missing final mark")
        dollars.append(balance)
        linked_cash = -uninvested * spy_ret * link
        linked_comm = -daily_turnover * COMMISSION * (1 + spy_ret) * link
        linked_slip = -daily_turnover * SLIPPAGE * (1 + spy_ret) * link
        total["cash"] += linked_cash
        total["commission"] += linked_comm
        total["slippage"] += linked_slip
        linked_positions = 0.0
        for j, v in sorted(values.items()):
            gross = v - targets[j]
            active = (gross - targets[j] * spy_ret) * link
            linked_positions += active
            holdings.append(
                {
                    "date": end,
                    "symbol": panel.symbols[j],
                    "adjusted_units": book[j],
                    "start_weight": targets[j] / before,
                    "pnl": gross,
                    "end_value": v,
                    "linked_active_usd": active,
                    **latest[j],
                }
            )
        total["stocks"] += linked_positions
        active_pnl = (balance - before * (1 + spy_ret)) * link
        if abs(active_pnl - linked_positions - linked_cash - linked_comm - linked_slip) > 1e-7:
            raise ValueError(f"daily attribution failed {end}")
        ledgers.append(
            {
                "date": end,
                "begin": before,
                "end": balance,
                "cash": uninvested,
                "turnover": daily_turnover,
                "commission": daily_turnover * COMMISSION,
                "slippage": daily_turnover * SLIPPAGE,
                "spy_return": spy_ret,
                "linked_stocks_usd": linked_positions,
                "linked_cash_usd": linked_cash,
                "linked_commission_usd": linked_comm,
                "linked_slippage_usd": linked_slip,
                "forced_exits": len(removed),
            }
        )
    path = np.asarray(dollars)
    replay = INITIAL * np.cumprod(1 + vector)
    np.testing.assert_allclose(path, replay, atol=1e-6, rtol=0)
    spy_end = INITIAL * panel.spy[last - 1] / panel.spy[first - 1]
    gap = balance - spy_end
    residual = float(gap - sum(total.values()))
    if abs(residual) > 1e-6:
        raise ValueError("terminal attribution failed")
    annual = (balance / INITIAL) ** (252 / len(path)) - (spy_end / INITIAL) ** (252 / len(path))
    scale = annual / gap if gap else None
    positions = pd.DataFrame(holdings)
    days = pd.DataFrame(ledgers)
    transactions = pd.DataFrame(fills)
    summary = {
        "strategy": name,
        "sessions": len(path),
        "initial": INITIAL,
        "terminal": balance,
        "spy_terminal": spy_end,
        "active_usd": gap,
        "cagr_difference": annual,
        "max_abs_nav_difference": float(np.max(np.abs(path - replay))),
        "residual_usd": residual,
        "linked_usd": dict(total),
        "linear_allocation_of_cagr_difference": {
            k: v * scale if scale is not None else None for k, v in total.items()
        },
        "commission_paid": float(days.commission.sum()),
        "slippage_paid": float(days.slippage.sum()),
        "mean_cash_share": float((days.cash / days.begin).mean()),
        "forced_exits": int(days.forced_exits.sum()),
        "fills": len(transactions),
    }
    groupings = []
    for group in ["symbol", "sector", "assets_bucket", "momentum_bucket"]:
        for label, part in positions.groupby(group, dropna=False):
            linked = float(part.linked_active_usd.sum())
            groupings.append(
                {
                    "group": group,
                    "label": label,
                    "security_days": len(part),
                    "average_weight": float(part.start_weight.sum() / len(path)),
                    "gross_pnl_usd": float(part.pnl.sum()),
                    "linked_active_usd": linked,
                    "allocated_cagr_gap": linked * scale if scale is not None else None,
                }
            )
    return summary, {
        "days": days,
        "positions": positions,
        "trades": transactions,
        "groups": pd.DataFrame(groupings).sort_values(["group", "linked_active_usd"]),
    }
